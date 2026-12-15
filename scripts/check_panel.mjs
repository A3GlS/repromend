// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Vitor Alberto Boarreto
// Provided "AS IS", without warranty of any kind. See LICENSE.
//
// O painel é um HTML só, com o JavaScript inline. Um parêntese a mais quebra a página
// inteira e nenhum teste Python percebe: este script compila cada <script> e falha se
// algum tiver erro de sintaxe. Uso: node scripts/check_panel.mjs
import { readFileSync } from "node:fs";

const file = new URL("../src/repromend/daemon/ui/index.html", import.meta.url);
const html = readFileSync(file, "utf8");
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);

if (scripts.length === 0) {
  console.error("Nenhum <script> encontrado no painel.");
  process.exit(1);
}
for (const [index, code] of scripts.entries()) {
  try {
    new Function(code);
  } catch (error) {
    console.error(`Erro de sintaxe no <script> ${index + 1} do painel: ${error.message}`);
    process.exit(1);
  }
}
console.log(`Painel: ${scripts.length} <script> sem erro de sintaxe.`);
