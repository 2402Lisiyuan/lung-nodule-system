// 通用流式 POST 请求读取器
// 注意：必须使用 fetch + ReadableStream，不能用 axios 一次性读取
export async function streamPost(url, formData, onChunk) {
  const response = await fetch(url, {
    method: 'POST',
    body: formData,
    headers: {
      Accept: 'text/event-stream'
    }
  })

  if (!response.ok) {
    let msg = `请求失败 (${response.status})`
    try {
      const text = await response.text()
      if (text) msg = text
    } catch (e) {}
    throw new Error(msg)
  }

  if (!response.body) {
    throw new Error('当前浏览器不支持流式响应')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder('utf-8')

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    const chunk = decoder.decode(value, { stream: true })
    if (chunk) onChunk(chunk)
  }

  const tail = decoder.decode()
  if (tail) onChunk(tail)
}