const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function listJavaScriptFiles(directory) {
  return fs.readdirSync(directory, {withFileTypes: true})
    .flatMap((entry) => {
      const entryPath = path.join(directory, entry.name);
      if (entry.isDirectory()) return listJavaScriptFiles(entryPath);
      return entry.isFile() && entry.name.endsWith(".js") ? [entryPath] : [];
    })
    .sort();
}

function loadGasSources(context) {
  const sourceDirectory = path.join(__dirname, "..", "..", "src");
  for (const filePath of listJavaScriptFiles(sourceDirectory)) {
    vm.runInNewContext(fs.readFileSync(filePath, "utf8"), context, {
      filename: filePath,
    });
  }
}

module.exports = {loadGasSources};
