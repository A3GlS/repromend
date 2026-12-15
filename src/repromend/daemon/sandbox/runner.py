# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Vitor Alberto Boarreto
# Provided "AS IS", without warranty of any kind. See LICENSE.

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from pathlib import Path

import docker
from docker.errors import APIError, NotFound
from docker.models.containers import Container
from docker.models.networks import Network

from repromend.schemas.config import AgentScopeConfig, PostgresServiceConfig, SandboxConfig
from repromend.schemas.events import CommandExecution, SandboxResult

# Mesmo código de saída do `timeout` do coreutils, para quem já lê esse padrão.
TIMEOUT_EXIT_CODE = 124


def container_user() -> str | None:
    """Usuário do container da aplicação: o mesmo do host, quando o host é POSIX.

    No Linux, o workspace sai de `mkdtemp` (modo 700, dono = usuário do daemon) e o
    container roda com `cap_drop=ALL`: como root sem CAP_DAC_OVERRIDE, ele nem consegue
    ler os arquivos. Rodando com o uid/gid do host, lê e escreve no workspace e não é
    root. No Windows/macOS o Docker Desktop traduz as permissões e o padrão da imagem vale.
    """
    getuid = getattr(os, "getuid", None)
    getgid = getattr(os, "getgid", None)
    if getuid is None or getgid is None:
        return None
    return f"{getuid()}:{getgid()}"


# Marca tudo o que a sandbox cria com a instância dona (um daemon por pasta de estado):
# se o daemon morrer no meio de um ciclo, o próximo início remove o que sobrou dele
# (remove_orphans), sem tocar na sandbox de outro daemon nem de um `repromend replay`.
SANDBOX_LABEL = "repromend.sandbox"
MANUAL_INSTANCE = "manual"

# Pasta onde nasce o clone de cada validação. Vazia: a pasta temporária do sistema, que
# serve com o daemon direto na máquina. Com o daemon em container, o container da aplicação
# é criado pelo Docker do host, que monta o caminho do host: a pasta precisa existir no mesmo
# caminho no host e no container do daemon (o compose monta `X:X`).
WORK_DIR_ENV = "REPROMEND_WORK_DIR"


def work_dir() -> Path | None:
    """Pasta configurada para os clones da sandbox, criada se faltar; None sem configuração."""
    raw = (os.getenv(WORK_DIR_ENV) or "").strip()
    if not raw:
        return None
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return path


def remove_orphans(instance: str, client: docker.DockerClient | None = None) -> int:
    """Remove containers e redes da sandbox desta instância que sobraram de uma interrupção."""
    client = client or docker.from_env()
    selector = {"label": f"{SANDBOX_LABEL}={instance}"}
    removed = 0
    for container in client.containers.list(all=True, filters=selector):
        container.remove(force=True, v=True)
        removed += 1
    for network in client.networks.list(filters=selector):
        network.remove()
        removed += 1
    return removed


class SandboxRunner:
    def __init__(self, repo_path: str | Path, instance: str = MANUAL_INSTANCE) -> None:
        self.repo_path = Path(repo_path).resolve()
        self.client = docker.from_env()
        self.labels = {SANDBOX_LABEL: instance}

    def run_validation(
        self,
        sandbox_cfg: SandboxConfig,
        agent_cfg: AgentScopeConfig,
        commit_sha: str = "HEAD",
        patches: dict[str, str] | None = None,
        extra_test_command: str | None = None,
    ) -> SandboxResult:
        """
        Clona o commit exato em diretório temporário, aplica patches opcionais,
        sobe Postgres em tmpfs + container isolado e executa setup, lint e testes.
        """
        run_id = uuid.uuid4().hex[:10]
        workspace = new_workspace(run_id)
        network: Network | None = None
        pg_container: Container | None = None
        app_container: Container | None = None
        executions: list[CommandExecution] = []

        try:
            self._prepare_workspace(workspace, commit_sha, patches or {})

            # Rede interna: permite app <-> postgres sem saída para internet
            network = self.client.networks.create(
                name=f"cg-net-{run_id}",
                driver="bridge",
                internal=not sandbox_cfg.network_access,
                labels=self.labels,
            )

            env_vars: dict[str, str] = {"PYTHONUNBUFFERED": "1"}
            user = container_user()
            if user is not None:
                # O uid do host não existe no /etc/passwd da imagem: HOME gravável.
                env_vars["HOME"] = "/tmp"

            if sandbox_cfg.postgres:
                pg = sandbox_cfg.postgres
                pg_host = f"cg-pg-{run_id}"
                pg_container = self._start_postgres(pg_host, network.name, pg)
                self._wait_postgres_ready(pg_container, pg.user, pg.db)
                env_vars.update(postgres_env_vars(pg, pg_host))

            # Variáveis declaradas em `sandbox.env` vencem as geradas acima.
            env_vars.update(sandbox_cfg.env)

            app_container = self.client.containers.run(
                image=sandbox_cfg.base_image,
                command="sleep infinity",
                detach=True,
                name=f"cg-app-{run_id}",
                labels=self.labels,
                network=network.name,
                working_dir="/workspace",
                volumes={str(workspace): {"bind": "/workspace", "mode": "rw"}},
                environment=env_vars,
                mem_limit=sandbox_cfg.mem_limit,
                nano_cpus=int(sandbox_cfg.cpu_cores * 1_000_000_000),
                pids_limit=128,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                user=user,
            )
            self._check_workspace_visible(app_container, workspace)

            # 1. Setup (migrations + seed de mocks)
            for cmd in sandbox_cfg.setup_commands:
                result = self._exec(app_container, cmd, sandbox_cfg.timeout_seconds)
                executions.append(result)
                if result.exit_code != 0:
                    return SandboxResult(
                        run_id=run_id,
                        success=False,
                        failed_stage="setup",
                        executions=executions,
                    )

            # 2. Lint estático do escopo
            if agent_cfg.lint_command:
                result = self._exec(
                    app_container, agent_cfg.lint_command, sandbox_cfg.timeout_seconds
                )
                executions.append(result)
                if result.exit_code != 0:
                    return SandboxResult(
                        run_id=run_id,
                        success=False,
                        failed_stage="lint",
                        executions=executions,
                    )

            # 3. Teste de reprodução (se fornecido) + unitários + contrato
            test_stages: list[tuple[str, str]] = []
            if extra_test_command:
                test_stages.append(("repro", extra_test_command))
            test_stages.append(("unit", agent_cfg.test_commands.unit))
            if agent_cfg.test_commands.contract:
                test_stages.append(("contract", agent_cfg.test_commands.contract))

            for stage, cmd in test_stages:
                result = self._exec(app_container, cmd, sandbox_cfg.timeout_seconds)
                executions.append(result)
                if result.exit_code != 0:
                    return SandboxResult(
                        run_id=run_id,
                        success=False,
                        failed_stage=stage,
                        executions=executions,
                    )

            return SandboxResult(run_id=run_id, success=True, executions=executions)

        finally:
            self._cleanup(app_container, pg_container, network, workspace)

    def _prepare_workspace(
        self,
        workspace: Path,
        commit_sha: str,
        patches: dict[str, str],
    ) -> None:
        subprocess.run(
            ["git", "clone", "--quiet", str(self.repo_path), str(workspace)],
            check=True,
        )
        if commit_sha.startswith("-"):  # o evento já valida; aqui é defesa em profundidade
            raise ValueError(f"commit_sha inválido: {commit_sha!r}")
        subprocess.run(
            ["git", "-C", str(workspace), "checkout", "--quiet", "--detach", commit_sha],
            check=True,
        )
        root = workspace.resolve()
        for rel_path, content in patches.items():
            # resolve() segue links simbólicos do repositório; is_relative_to compara
            # pastas (o startswith de string aceitava "/tmp/ws-evil" para "/tmp/ws").
            target = (workspace / rel_path).resolve()
            if not target.is_relative_to(root) or target == root:
                raise ValueError(f"Tentativa de escrita fora do workspace: {rel_path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

    def _check_workspace_visible(self, container: Container, workspace: Path) -> None:
        """Falha cedo, com a causa, quando o Docker montou uma pasta vazia no lugar do clone.

        Acontece com o daemon em container sem REPROMEND_WORK_DIR: o caminho do clone só
        existe dentro do container do daemon, e o Docker do host cria uma pasta vazia com
        esse nome. Sem a checagem, o ciclo seguia e o lint falhava com "No such file".
        """
        exit_code, _ = container.exec_run(["test", "-d", "/workspace/.git"])
        if exit_code != 0:
            raise RuntimeError(
                f"A sandbox não enxergou o clone em {workspace}: /workspace está vazio. "
                f"Com o daemon em container, defina {WORK_DIR_ENV} com uma pasta montada no "
                "mesmo caminho no host e no container (ex.: /tmp/repromend-work:"
                "/tmp/repromend-work)."
            )

    def _start_postgres(
        self,
        name: str,
        network_name: str,
        pg: PostgresServiceConfig,
    ) -> Container:
        # Sem root: a imagem oficial aceita rodar direto como "postgres" (o entrypoint pula o
        # chown e o gosu), então dá para tirar todas as capabilities. O tmpfs nasce do root;
        # com mode=1777 o postgres cria PGDATA numa subpasta, já com dono e 0700.
        environment = {
            "POSTGRES_DB": pg.db,
            "POSTGRES_USER": pg.user,
            "POSTGRES_PASSWORD": pg.password,
        }
        tmpfs_cfg = None
        if pg.tmpfs:
            tmpfs_cfg = {
                "/var/lib/postgresql/data": f"rw,noexec,nosuid,mode=1777,size={pg.tmpfs_size}"
            }
            environment["PGDATA"] = "/var/lib/postgresql/data/pgdata"
        return self.client.containers.run(
            image=pg.image,
            detach=True,
            name=name,
            network=network_name,
            environment=environment,
            tmpfs=tmpfs_cfg,
            labels=self.labels,
            user="postgres",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            pids_limit=256,
            mem_limit="512m",
        )

    def _wait_postgres_ready(
        self,
        pg_container: Container,
        user: str,
        db: str,
        timeout: int = 20,
    ) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            # Por TCP: durante a inicialização o entrypoint sobe um servidor temporário só no
            # socket Unix e depois o desliga; pelo socket, o pg_isready dizia "pronto" cedo.
            exit_code, _ = pg_container.exec_run(
                ["pg_isready", "-h", "127.0.0.1", "-U", user, "-d", db]
            )
            if exit_code == 0:
                return
            time.sleep(0.3)
        raise TimeoutError("Postgres efêmero não ficou pronto dentro do limite de tempo.")

    def _exec(
        self,
        container: Container,
        command: str,
        timeout_seconds: int,
    ) -> CommandExecution:
        """Executa um comando no container, limitado a `timeout_seconds`.

        O Docker não tem limite de tempo para `exec_run`. Estourado o limite, o container é
        derrubado (a sandbox é descartável), o que encerra o exec pendente, e a etapa falha
        com o código 124.
        """
        started = time.monotonic()
        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(container.exec_run, cmd=["sh", "-lc", command], demux=True)
        try:
            exit_code, output = future.result(timeout=timeout_seconds)
        except FutureTimeoutError:
            try:
                container.kill()
            except (NotFound, APIError):
                pass
            pool.shutdown(wait=False, cancel_futures=True)
            return CommandExecution(
                command=command,
                exit_code=TIMEOUT_EXIT_CODE,
                stdout="",
                stderr=f"Tempo limite de {timeout_seconds}s excedido; sandbox encerrada.",
                duration_seconds=round(time.monotonic() - started, 3),
            )
        pool.shutdown(wait=False)
        duration = round(time.monotonic() - started, 3)
        raw_out, raw_err = output or (b"", b"")
        return CommandExecution(
            command=command,
            exit_code=exit_code,
            stdout=(raw_out or b"").decode("utf-8", errors="replace"),
            stderr=(raw_err or b"").decode("utf-8", errors="replace"),
            duration_seconds=duration,
        )

    def _cleanup(
        self,
        app_container: Container | None,
        pg_container: Container | None,
        network: Network | None,
        workspace: Path,
    ) -> None:
        for container in (app_container, pg_container):
            if container is not None:
                try:
                    container.remove(force=True)
                except (NotFound, APIError):
                    pass
        if network is not None:
            try:
                network.remove()
            except (NotFound, APIError):
                pass
        shutil.rmtree(workspace, ignore_errors=True)


def new_workspace(run_id: str) -> Path:
    """Pasta vazia e exclusiva para o clone de uma validação."""
    return Path(tempfile.mkdtemp(prefix=f"repromend-{run_id}-", dir=work_dir()))


def postgres_env_vars(pg: PostgresServiceConfig, host: str) -> dict[str, str]:
    """Variáveis do Postgres efêmero para o container da aplicação.

    `DATABASE_URL` usa o driver psycopg do SQLAlchemy; `REPROMEND_PG_URL` é a URL libpq pura
    (`postgresql://`), para fixtures que conectam direto com psycopg ou criam bancos.
    """
    credentials = f"{pg.user}:{pg.password}@{host}:5432/{pg.db}"
    return {
        "DATABASE_URL": f"postgresql+psycopg://{credentials}",
        "REPROMEND_PG_URL": f"postgresql://{credentials}",
        "REPROMEND_PG_HOST": host,
        "REPROMEND_PG_PORT": "5432",
        "REPROMEND_PG_USER": pg.user,
        "REPROMEND_PG_PASSWORD": pg.password,
        "REPROMEND_PG_DB": pg.db,
    }
