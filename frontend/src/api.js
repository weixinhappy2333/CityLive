export async function api(path, {method = 'GET', body, token} = {}) {
  let response
  try {
    response = await fetch('/api' + path, {method, headers: {'Content-Type': 'application/json', 'X-Request-ID': crypto.randomUUID(), ...(token ? {Authorization: 'Bearer ' + token} : {})}, ...(body ? {body: JSON.stringify(body)} : {})})
  } catch { throw new Error('连接失败，请检查网络后重试。') }
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = typeof data.detail === 'string' ? data.detail : '输入有误，请检查后重试'
    throw new Error(`${detail}（${response.status}，请求 ${response.headers.get('X-Request-ID') || '未知'}）`)
  }
  return data
}
