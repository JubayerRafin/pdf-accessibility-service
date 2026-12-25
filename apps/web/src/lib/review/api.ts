import { ENGINE_URL } from "@/lib/engine";

import type {
  AttentionItem,
  BlockLine,
  FormEdits,
  PlanEdits,
  QueueItem,
  RepairEdits,
  ReviewPayload,
  SamePictureCopied,
  SamePictureTarget,
  ReadAloud,
  SplitRequest,
  WordEdits,
} from "./types";

export class ReviewError extends Error {
  constructor(
    message: string,
    public status: number,
    public items: string[] = [],
  ) {
    super(message);
  }
}

async function call<T>(token: string, path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${ENGINE_URL}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", "X-Reviewer-Token": token, ...init.headers },
  });
  if (!res.ok) {
    let message = `The engine answered ${res.status}.`;
    let items: string[] = [];
    try {
      const body = await res.json();
      const d = body.detail;
      if (typeof d === "string") message = d;
      else if (d?.message) {
        message = d.message;
        items = d.open_items ?? [];
      }
    } catch {
      /* not JSON */
    }
    throw new ReviewError(message, res.status, items);
  }
  return (await res.json()) as T;
}

export const reviewApi = {
  queue: (token: string) => call<QueueItem[]>(token, "/v1/review/queue"),
  attention: (token: string) => call<AttentionItem[]>(token, "/v1/review/attention"),
  job: (token: string, id: string) => call<ReviewPayload>(token, `/v1/review/jobs/${id}`),
  edit: (token: string, id: string, edits: PlanEdits) =>
    call<ReviewPayload>(token, `/v1/review/jobs/${id}/plan`, {
      method: "PUT",
      body: JSON.stringify(edits),
    }),
  blockLines: (token: string, id: string, block: string) =>
    call<{ lines: BlockLine[] }>(token, `/v1/review/jobs/${id}/blocks/${encodeURIComponent(block)}/lines`),
  split: (token: string, id: string, request: SplitRequest) =>
    call<ReviewPayload>(token, `/v1/review/jobs/${id}/split`, {
      method: "POST",
      body: JSON.stringify(request),
    }),
  editRepair: (token: string, id: string, edits: RepairEdits) =>
    call<ReviewPayload>(token, `/v1/review/jobs/${id}/repair`, {
      method: "PUT",
      body: JSON.stringify(edits),
    }),
  editForms: (token: string, id: string, edits: FormEdits) =>
    call<ReviewPayload>(token, `/v1/review/jobs/${id}/forms`, {
      method: "PUT",
      body: JSON.stringify(edits),
    }),
  editWord: (token: string, id: string, edits: WordEdits) =>
    call<ReviewPayload>(token, `/v1/review/jobs/${id}/word`, {
      method: "PUT",
      body: JSON.stringify(edits),
    }),
  async wordPicture(token: string, id: string, index: number) {
    const res = await fetch(`${ENGINE_URL}/v1/review/jobs/${id}/word/pictures/${index}`, {
      headers: { "X-Reviewer-Token": token },
    });
    if (!res.ok) throw new ReviewError("Picture not available.", res.status);
    return URL.createObjectURL(await res.blob());
  },
  decide: (token: string, id: string, approved: boolean, reviewer: string, note: string) =>
    call<{ status: string }>(token, `/v1/jobs/${id}/review`, {
      method: "POST",
      body: JSON.stringify({ approved, reviewer, note }),
    }),
  copyDescription: (token: string, id: string, picture: string, targets: SamePictureTarget[]) =>
    call<SamePictureCopied>(token, `/v1/review/jobs/${id}/same-pictures`, {
      method: "POST",
      body: JSON.stringify({ id: picture, targets }),
    }),
  async pictureImage(token: string, id: string, picture: string) {
    const res = await fetch(`${ENGINE_URL}/v1/review/jobs/${id}/pictures/${encodeURIComponent(picture)}`, {
      headers: { "X-Reviewer-Token": token },
    });
    if (!res.ok) throw new ReviewError("Picture not available.", res.status);
    return URL.createObjectURL(await res.blob());
  },
  readAloud: (token: string, id: string) => call<ReadAloud>(token, `/v1/review/jobs/${id}/read-aloud`),
  async pageImage(token: string, id: string, page: number, version: "fixed" | "original") {
    const res = await fetch(`${ENGINE_URL}/v1/review/jobs/${id}/pages/${page}?version=${version}`, {
      headers: { "X-Reviewer-Token": token },
    });
    if (!res.ok) throw new ReviewError("Page image not available.", res.status);
    return URL.createObjectURL(await res.blob());
  },
};
