export type DocumentSaveState = "idle" | "pending" | "saving" | "saved" | "error";
export type DocumentSaveOptions = { automatic?: boolean };
export type DocumentSaveSnapshot = { state: DocumentSaveState; dirty: boolean; error: string };

/** Debounce edits and serialize writes; an old response never acknowledges newer edits. */
export class DocumentAutosave {
  private revision = 0;
  private savedRevision = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private inFlight: Promise<boolean> | undefined;
  private listeners = new Set<(value: DocumentSaveSnapshot) => void>();
  private active = true;
  private enabled = false;
  private ready = true;
  private state: DocumentSaveState = "idle";
  private error = "";
  private delay: number;
  save: (options: DocumentSaveOptions) => unknown | Promise<unknown>;

  constructor(save: DocumentAutosave["save"], delay = 900) { this.save = save; this.delay = delay; }
  updateSave(save: DocumentAutosave["save"]) { this.save = save; }

  get snapshot(): DocumentSaveSnapshot { return { state: this.state, dirty: this.revision !== this.savedRevision, error: this.error }; }
  subscribe(listener: (value: DocumentSaveSnapshot) => void) { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; }
  private publish(state: DocumentSaveState, error = "") {
    this.state = state; this.error = error;
    this.listeners.forEach((listener) => listener(this.snapshot));
  }
  configure(enabled: boolean, ready: boolean) {
    this.enabled = enabled; this.ready = ready;
    if (this.snapshot.dirty && this.state !== "error") this.schedule();
  }
  resume() { this.active = true; if (this.snapshot.dirty && this.state !== "error") this.schedule(); }
  pause() { this.active = false; this.cancelTimer(); }
  private cancelTimer() { if (this.timer !== undefined) clearTimeout(this.timer); this.timer = undefined; }
  private schedule() {
    this.cancelTimer();
    if (!this.active || !this.enabled || !this.ready || this.inFlight) return;
    this.timer = setTimeout(() => { this.timer = undefined; void this.flush(false, true); }, this.delay);
  }
  changed() {
    this.revision += 1;
    this.publish(this.inFlight ? "saving" : "pending");
    this.schedule();
  }
  async flush(force = false, automatic = false): Promise<boolean> {
    this.cancelTimer();
    if (this.inFlight) {
      if (!await this.inFlight) return false;
      return this.snapshot.dirty ? this.flush(false, automatic) : true;
    }
    if (!force && !this.snapshot.dirty) return true;
    if (!this.ready) return false;
    const revision = this.revision;
    const save = this.save;
    this.publish("saving");
    const request = Promise.resolve().then(() => save({ automatic })).then((result) => {
      if (result === null || result === false) throw new Error("Changes could not be saved. Review the message above and retry.");
      this.savedRevision = revision;
      this.publish(this.snapshot.dirty ? "pending" : "saved");
      return true;
    }).catch((error: unknown) => {
      this.publish("error", error instanceof Error ? error.message : "Changes could not be saved.");
      return false;
    });
    this.inFlight = request;
    const success = await request;
    this.inFlight = undefined;
    if (success && this.snapshot.dirty) this.schedule();
    return success && (!this.snapshot.dirty || await this.flush(false, automatic));
  }
}
