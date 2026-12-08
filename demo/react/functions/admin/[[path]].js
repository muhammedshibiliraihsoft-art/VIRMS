export async function onRequest(context) {
  const { request, env } = context;
  const backendOrigin = (env.BACKEND_ORIGIN || '').replace(/\/+$/, '');
  if (!backendOrigin) {
    return new Response(
      JSON.stringify({ detail: 'BACKEND_ORIGIN is not configured on Cloudflare Pages.' }),
      { status: 500, headers: { 'Content-Type': 'application/json' } },
    );
  }

  const incomingUrl = new URL(request.url);
  const targetUrl = `${backendOrigin}${incomingUrl.pathname}${incomingUrl.search}`;

  const headers = new Headers(request.headers);
  headers.delete('host');
  headers.set('x-forwarded-proto', 'https');
  headers.set('x-forwarded-host', incomingUrl.host);

  const hasBody = request.method !== 'GET' && request.method !== 'HEAD';
  const upstreamResponse = await fetch(targetUrl, {
    method: request.method,
    headers,
    body: hasBody ? request.body : undefined,
    redirect: 'manual',
  });

  const responseHeaders = new Headers(upstreamResponse.headers);
  const location = responseHeaders.get('location');
  if (location && location.startsWith(backendOrigin)) {
    responseHeaders.set('location', location.slice(backendOrigin.length) || '/');
  }

  return new Response(upstreamResponse.body, {
    status: upstreamResponse.status,
    statusText: upstreamResponse.statusText,
    headers: responseHeaders,
  });
}
