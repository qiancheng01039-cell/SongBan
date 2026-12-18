import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)));
const webAccess = await import(pathToFileURL(resolve(ROOT, "src/main/web-access.ts")).href);

assert.equal(webAccess.isWebAccessEnabled(undefined), false);
assert.equal(webAccess.isWebAccessEnabled({}), false);
assert.equal(webAccess.isWebAccessEnabled({ webAccess: "true" }), false);
assert.equal(webAccess.isWebAccessEnabled({ webAccess: true }), true);

const search = webAccess.parseSearchResponse(`
  <rss><channel>
    <item><title>睡眠与规律作息</title><link>https://www.example.org/sleep</link><description><![CDATA[<b>一般健康信息</b>]]></description></item>
    <item><title>危险链接</title><link>javascript:alert(1)</link><description>ignored</description></item>
  </channel></rss>
`, "规律作息", 5);
assert.equal(search.sources.length, 1);
assert.equal(search.sources[0].title, "睡眠与规律作息");
assert.equal(search.sources[0].url, "https://www.example.org/sleep");
assert.equal(search.sources[0].snippet, "一般健康信息");

const page = webAccess.parseWebPageContent(
  "<html><head><title>公开健康资料</title><script>secret()</script></head><body><main><h1>规律作息</h1><p>保持固定起床时间。</p></main></body></html>",
  new URL("https://www.example.org/health")
);
assert.equal(page.title, "公开健康资料");
assert.equal(page.text.includes("secret()"), false);
assert.equal(page.text.includes("保持固定起床时间"), true);

const blocked = [
  "http://localhost/admin",
  "http://127.0.0.1",
  "http://10.0.0.8",
  "http://172.16.2.3",
  "http://192.168.1.2",
  "http://169.254.169.254",
  "http://[::1]",
  "http://example.com:8080",
  "ftp://example.org/file"
];
for (const url of blocked) {
  await assert.rejects(() => webAccess.assertPublicHttpUrl(url), Error, url);
}

console.log("PASS: web consent gate, public URL restrictions, search citations, and page sanitization");
