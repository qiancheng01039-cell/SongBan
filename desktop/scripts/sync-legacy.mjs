import { copyFileSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const source = resolve(root, "..", "health-assistant-prototype.html");
const target = resolve(root, "src", "renderer", "public", "legacy", "health-assistant-prototype.html");

mkdirSync(dirname(target), { recursive: true });
const sourceContent = readFileSync(source);
let targetContent = Buffer.alloc(0);
try {
  targetContent = readFileSync(target);
} catch {
  // The generated copy does not exist yet.
}
if (!sourceContent.equals(targetContent)) copyFileSync(source, target);
for (const file of ["songban.js", "songban.css"]) {
  copyFileSync(resolve(dirname(source), file), resolve(dirname(target), file));
}
mkdirSync(resolve(dirname(target), "board"), { recursive: true });
copyFileSync(resolve(dirname(source), "board/icon.png"), resolve(dirname(target), "board/icon.png"));
