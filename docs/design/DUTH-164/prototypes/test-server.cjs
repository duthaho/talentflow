// Static file server for the prototype checks: localhost only, random port, no path escapes.
const http = require("http");
const fs = require("fs");
const path = require("path");

const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript", ".woff2": "font/woff2" };

function serve(ROOT) {
  const server = http.createServer((req, res) => {
    let file;
    try {
      file = path.join(ROOT, decodeURIComponent(new URL(req.url, "http://x").pathname));
    } catch {
      res.writeHead(400).end();
      return;
    }
    const rel = path.relative(ROOT, file);
    if (rel.startsWith("..") || path.isAbsolute(rel) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { "content-type": TYPES[path.extname(file)] || "application/octet-stream" });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server)));
}

module.exports = { serve };
