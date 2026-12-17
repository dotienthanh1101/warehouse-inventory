import {apiFetch} from './authClient.js';
export default async function api(path, body, method, timeoutMs = 180000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await apiFetch(path, {
      method: method || (body === undefined ? 'GET' : 'POST'),
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: 'no-store',
      signal: controller.signal,
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(
        typeof data.detail === 'string' ? data.detail
          : Array.isArray(data.detail)
            ? data.detail.map((item) => item.msg).join('; ')
            : `Yêu cầu thất bại: HTTP ${response.status}`
      );
    }
    return data;
  } catch (error) {
    if (error.name === 'AbortError') {
      throw new Error(
        'Hết thời gian chờ. Backend có thể vẫn đang xử lý. '
        + 'Tải lại bản nháp để kiểm tra trước khi thử lại.'
      );
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}
