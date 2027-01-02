import { describe, expect, it } from "vitest";

import { createSingleFlight } from "./singleFlight";

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("createSingleFlight", () => {
  it("shares one in-flight token refresh", async () => {
    const run = createSingleFlight<string>();
    const gate = deferred<string>();
    let calls = 0;
    const task = () => {
      calls += 1;
      return gate.promise;
    };
    const first = run(task);
    const second = run(task);
    expect(calls).toBe(1);
    gate.resolve("new-access-token");
    await expect(Promise.all([first, second])).resolves.toEqual(["new-access-token", "new-access-token"]);
  });

  it("releases the flight after rejection", async () => {
    const run = createSingleFlight<string>();
    const gate = deferred<string>();
    const first = run(() => gate.promise);
    gate.reject(new Error("refresh rejected"));
    await expect(first).rejects.toThrow("refresh rejected");
    await expect(run(async () => "retry-ok")).resolves.toBe("retry-ok");
  });

  it("allows a new request after completion", async () => {
    const run = createSingleFlight<number>();
    let calls = 0;
    await run(async () => ++calls);
    await run(async () => ++calls);
    expect(calls).toBe(2);
  });
});
