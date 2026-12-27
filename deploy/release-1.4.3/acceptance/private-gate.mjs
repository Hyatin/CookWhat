import http from 'node:http';
import fs from 'node:fs';
import {timingSafeEqual} from 'node:crypto';

const [accessFile, outerPort, innerPort] = process.argv.slice(2);
const host = '127.0.0.1';
const expectedHost = host + ':' + outerPort;
const expected = Buffer.from('Basic ' + Buffer.from('cookwhat:' + fs.readFileSync(accessFile,'utf8').trim()).toString('base64'));
const authPaths = new Set(['/api/site-auth/login','/api/site-auth/logout','/api/site-auth/session']);
http.createServer((request, response) => {
  const fail = (status, headers = {}) => response.writeHead(status, {'Cache-Control':'no-store',...headers}).end();
  if (request.headers.host !== expectedHost || !request.url.startsWith('/') || request.url.startsWith('//')) return fail(421);
  const authorization = Buffer.from(request.headers.authorization || '');
  if (authorization.length !== expected.length || !timingSafeEqual(authorization, expected))
    return fail(401, {'WWW-Authenticate':'Basic realm="CookWhat private acceptance"' });
  const url = new URL(request.url, 'http://' + expectedHost);
  if (!['GET','HEAD','POST'].includes(request.method)) return fail(405);
  if (request.method === 'POST' && request.headers.origin !== 'http://' + expectedHost) return fail(403);
  const path = url.pathname;
  if (!(/^\/(cook|cookwhat)(\/|$)/.test(path) || authPaths.has(path))) return fail(404);
  if (/\/account\/(register|forgot|reset|verify|resend-code)(\/|$)/.test(path)) return fail(404);
  const headers = {...request.headers};
  for (const name of Object.keys(headers)) {
    if (['authorization','connection','proxy-authorization','forwarded','x-cookwhat-site-identity'].includes(name) || name.startsWith('x-forwarded-')) delete headers[name];
  }
  const proxy = http.request({host, port: innerPort, method: request.method, path: url.pathname + url.search, headers}, upstream => {
    response.writeHead(upstream.statusCode, {...upstream.headers, 'Cache-Control':'no-store', 'X-Robots-Tag':'noindex, nofollow'});
    upstream.pipe(response);
  });
  proxy.setTimeout(60_000, () => proxy.destroy());
  proxy.on('error', () => response.headersSent ? response.destroy() : fail(502));
  response.on('close', () => proxy.destroy());
  request.pipe(proxy);
}).listen(Number(outerPort),host);
