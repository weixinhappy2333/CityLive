export async function api(path, {method = 'GET', body, token} = {}) {
  let response
  try {
    response = await fetch('/api' + path, {method, headers: {'Content-Type': 'application/json', 'X-Request-ID': crypto.randomUUID(), ...(token ? {Authorization: 'Bearer ' + token} : {})}, ...(body ? {body: JSON.stringify(body)} : {})})
  } catch { throw new Error('无法连接 CityLive 服务，请确认本机服务已启动，再刷新页面重试。') }
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    if(response.status===401&&token)window.dispatchEvent(new Event('citylive:session-expired'))
    const detail = typeof data.detail === 'string' ? data.detail : '输入有误，请检查后重试'
    const retry = response.status === 429 ? `，请在 ${response.headers.get('Retry-After') || '数'} 秒后重试` : ''
    throw new Error(`${detail}${retry}（${response.status}，请求 ${response.headers.get('X-Request-ID') || '未知'}）`)
  }
  return data
}
