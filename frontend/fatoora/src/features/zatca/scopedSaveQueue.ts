// Serialize draft writes and invalidate both queued work and late results when
// the business, environment or document changes, even if the user switches back.
export class ScopedSaveQueue {
  private scope = "";
  private generation = 0;
  private tail: Promise<unknown> = Promise.resolve();

  activate(scope: string) { this.scope = scope; this.generation += 1; }
  deactivate() { this.scope = ""; this.generation += 1; }
  capture() { return { scope: this.scope, generation: this.generation }; }
  owns(token: { scope: string; generation: number }) { return Boolean(this.scope) && token.scope === this.scope && token.generation === this.generation; }

  run<T>(scope: string, action: () => Promise<T>): Promise<T> {
    const token = this.capture();
    const current = () => { if (scope !== token.scope || !this.owns(token)) throw new Error("The Phase 2 workspace changed. Return to the intended draft before saving again."); };
    const result = this.tail.catch(() => undefined).then(async () => {
      current();
      const value = await action();
      current();
      return value;
    });
    this.tail = result;
    return result;
  }
}
