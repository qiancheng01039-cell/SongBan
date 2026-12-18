import { lookup } from "node:dns/promises";
import { isIP } from "node:net";

export interface WebSource {
  title: string;
  url: string;
  snippet: string;
}

const MAX_RESPONSE_BYTES = 1_500_000;
const MAX_REDIRECTS = 3;
const REQUEST_TIMEOUT_MS = 12_000;
const ALLOWED_PORTS = new Set(["", "80", "443"]);

function normalizedHostname(hostname: string): string {
  return hostname.replace(/^\[|\]$/g, "").toLowerCase().replace(/\.$/, "");
}

function isPrivateIpv4(address: string): boolean {
  const parts = address.split(".").map(Number);
  if (parts.length !== 4 || parts.some(part => !Number.isInteger(part) || part < 0 || part > 255)) return true;
  const [first, second, third] = parts;
  return (
    first === 0 ||
    first === 10 ||
    first === 127 ||
    (first === 100 && second >= 64 && second <= 127) ||
    (first === 169 && second === 254) ||
    (first === 172 && second >= 16 && second <= 31) ||
    (first === 192 && second === 0 && (third === 0 || third === 2)) ||
    (first === 192 && second === 168) ||
    (first === 198 && (second === 18 || second === 19)) ||
    (first === 198 && second === 51 && third === 100) ||
    (first === 203 && second === 0 && third === 113) ||
    first >= 224
  );
}

function isPrivateIpv6(address: string): boolean {
  const value = address.toLowerCase().replace(/^\[|\]$/g, "");
  if (value === "::" || value === "::1") return true;
  if (value.startsWith("fe8") || value.startsWith("fe9") || value.startsWith("fea") || value.startsWith("feb")) return true;
  if (value.startsWith("fc") || value.startsWith("fd")) return true;
  const mapped = value.match(/^::ffff:(\d+\.\d+\.\d+\.\d+)$/);
  return mapped ? isPrivateIpv4(mapped[1]) : false;
}

function isPrivateAddress(address: string): boolean {
  const version = isIP(address);
  if (version === 4) return isPrivateIpv4(address);
  if (version === 6) return isPrivateIpv6(address);
  return true;
}

export async function assertPublicHttpUrl(rawUrl: string): Promise<URL> {
  let url: URL;
  try {
    url = new URL(rawUrl);
  } catch {
    throw new Error("网址格式无效");
  }
  if (!["http:", "https:"].includes(url.protocol)) throw new Error("仅允许访问 HTTP 或 HTTPS 公网网页");
  if (!ALLOWED_PORTS.has(url.port)) throw new Error("仅允许访问 80 或 443 端口");
  if (url.username || url.password) throw new Error("网址不能包含账号或密码");
  const hostname = normalizedHostname(url.hostname);
  if (!hostname || hostname === "localhost" || hostname.endsWith(".localhost") || hostname.endsWith(".local")) {
    throw new Error("禁止访问本机或局域网地址");
  }
  const addresses = await lookup(hostname, { all: true, verbatim: true });
  if (!addresses.length) throw new Error("无法解析该网址");
  if (addresses.some(item => isPrivateAddress(item.address))) throw new Error("禁止访问本机或内网地址");
  return url;
}

async function fetchPublic(rawUrl: string): Promise<{ url: URL; response: Response }> {
  let currentUrl = await assertPublicHttpUrl(rawUrl);
  for (let redirect = 0; redirect <= MAX_REDIRECTS; redirect += 1) {
    const response = await fetch(currentUrl, {
      method: "GET",
      redirect: "manual",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      headers: {
        "User-Agent": "GuardianHealthDesktop/0.1 (+public-wellness-research)",
        "Accept": "text/html,application/xhtml+xml,application/xml,application/json,text/plain;q=0.8"
      }
    });
    if ([301, 302, 303, 307, 308].includes(response.status)) {
      const location = response.headers.get("location");
      if (!location) throw new Error("网页跳转缺少目标地址");
      if (redirect === MAX_REDIRECTS) throw new Error("网页跳转次数过多");
      currentUrl = await assertPublicHttpUrl(new URL(location, currentUrl).toString());
      continue;
    }
    if (!response.ok) throw new Error(`网页请求失败（HTTP ${response.status}）`);
    return { url: currentUrl, response };
  }
  throw new Error("网页跳转次数过多");
}

function decodeHtml(value: string): string {
  const entities: Record<string, string> = {
    amp: "&",
    lt: "<",
    gt: ">",
    quot: "\"",
    apos: "'",
    nbsp: " "
  };
  return value
    .replace(/&#(\d+);/g, (_, code) => String.fromCodePoint(Number(code)))
    .replace(/&#x([\da-f]+);/gi, (_, code) => String.fromCodePoint(Number.parseInt(code, 16)))
    .replace(/&([a-z]+);/gi, (match, name) => entities[name.toLowerCase()] ?? match);
}

function stripHtml(value: string): string {
  return decodeHtml(
    value
      .replace(/<(script|style|noscript|svg|template)[^>]*>[\s\S]*?<\/\1>/gi, " ")
      .replace(/<!--[\s\S]*?-->/g, " ")
      .replace(/<!\[CDATA\[|\]\]>/g, " ")
      .replace(/<[^>]+>/g, " ")
  ).replace(/\s+/g, " ").trim();
}

async function readLimitedBody(response: Response): Promise<string> {
  const contentType = response.headers.get("content-type") || "";
  if (!/text\/html|text\/xml|application\/xhtml\+xml|application\/xml|application\/json|text\/plain/i.test(contentType)) {
    throw new Error("该网页不是可读取的文本内容");
  }
  const contentLength = Number(response.headers.get("content-length") || 0);
  if (contentLength > MAX_RESPONSE_BYTES) throw new Error("网页内容过大");
  if (!response.body) return "";
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      total += value.byteLength;
      if (total > MAX_RESPONSE_BYTES) throw new Error("网页内容过大");
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  return Buffer.concat(chunks.map(chunk => Buffer.from(chunk))).toString("utf8");
}

export function isWebAccessEnabled(value: unknown): boolean {
  return Boolean(value && typeof value === "object" && (value as { webAccess?: unknown }).webAccess === true);
}

export function parseSearchResponse(xml: string, query: string, limit = 5): { query: string; sources: WebSource[] } {
  const items = [...xml.matchAll(/<item\b[^>]*>([\s\S]*?)<\/item>/gi)].slice(0, Math.max(1, Math.min(limit, 8)));
  const sources = items.map(match => {
    const block = match[1];
    const title = stripHtml(block.match(/<title\b[^>]*>([\s\S]*?)<\/title>/i)?.[1] || "未命名网页");
    const url = decodeHtml(block.match(/<link\b[^>]*>([\s\S]*?)<\/link>/i)?.[1] || "").trim();
    const snippet = stripHtml(block.match(/<description\b[^>]*>([\s\S]*?)<\/description>/i)?.[1] || "").slice(0, 360);
    return { title, url, snippet };
  }).filter(item => item.url && /^https?:\/\//i.test(item.url));
  return { query, sources };
}

export async function searchPublicWeb(query: string, limit = 5): Promise<{ query: string; sources: WebSource[] }> {
  const cleanQuery = query.trim();
  if (cleanQuery.length < 2 || cleanQuery.length > 160) throw new Error("搜索词长度应在 2 到 160 个字符之间");
  const searchUrl = `https://www.bing.com/search?format=rss&q=${encodeURIComponent(cleanQuery)}`;
  const { response } = await fetchPublic(searchUrl);
  return parseSearchResponse(await readLimitedBody(response), cleanQuery, limit);
}

export function parseWebPageContent(body: string, url: URL): WebSource & { text: string } {
  const title = stripHtml(body.match(/<title\b[^>]*>([\s\S]*?)<\/title>/i)?.[1] || url.hostname).slice(0, 180);
  const mainContent = body.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1]
    || body.match(/<article\b[^>]*>([\s\S]*?)<\/article>/i)?.[1]
    || body;
  return {
    title,
    url: url.toString(),
    snippet: "",
    text: stripHtml(mainContent).slice(0, 12_000)
  };
}

export async function readPublicWebPage(rawUrl: string): Promise<WebSource & { text: string }> {
  const { url, response } = await fetchPublic(rawUrl);
  return parseWebPageContent(await readLimitedBody(response), url);
}
