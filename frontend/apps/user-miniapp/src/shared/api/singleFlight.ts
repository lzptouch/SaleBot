/**
 * 并发调用共享同一个 Promise：token 刷新只发一次请求，结束后自动释放。
 */
export function createSingleFlight<T>(): (task: () => Promise<T>) => Promise<T> {
  let inFlight: Promise<T> | null = null;

  return (task: () => Promise<T>) => {
    if (!inFlight) {
      inFlight = task().finally(() => {
        inFlight = null;
      });
    }
    return inFlight;
  };
}
