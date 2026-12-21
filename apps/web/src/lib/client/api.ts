import type { BatchDetail, BatchSummary, Me, RegisterResult } from "./types";

export const ENGINE_URL = process.env.NEXT_PUBLIC_ENGINE_URL ?? "http://localhost:8000";

export class ClientError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

async function detail(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
  } catch {
    /* not JSON */
  }
  return res.status === 429
    ? "Too many requests. Please wait a minute."
    : `Something went wrong (the server answered ${res.status}).`;
}

async function call<T>(token: string, path: string, init: RequestInit = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${ENGINE_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`, ...init.headers },
    });
  } catch {
    throw new ClientError("The service could not be reached. Please check your connection.", 0);
  }
  if (!res.ok) throw new ClientError(await detail(res), res.status);
  return (await res.json()) as T;
}

const DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

/** PUT the bytes to a signed upload link, reporting progress (fetch has no upload progress). */
export function putFile(url: string, file: File, onProgress: (share: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    const lower = file.name.toLowerCase();
    xhr.setRequestHeader(
      "Content-Type",
      lower.endsWith(".zip") ? "application/zip" : lower.endsWith(".docx") ? DOCX_TYPE : "application/pdf",
    );
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? resolve()
        : reject(new ClientError(`The upload stopped (the server answered ${xhr.status}).`, xhr.status));
    xhr.onerror = () => reject(new ClientError("The upload stopped. Please check your connection.", 0));
    xhr.send(file);
  });
}

export const clientApi = {
  me: (t: string) => call<Me>(t, "/v1/client/me"),
  batches: (t: string) => call<BatchSummary[]>(t, "/v1/client/batches"),
  batch: (t: string, id: string) => call<BatchDetail>(t, `/v1/client/batches/${id}`),
  newBatch: (t: string) => call<BatchSummary>(t, "/v1/client/batches", { method: "POST" }),
  slot: (t: string, batch: string, file: File) =>
    call<{ upload_key: string; upload_url: string }>(t, `/v1/client/batches/${batch}/uploads`, {
      method: "POST",
      body: JSON.stringify({ file_name: file.name, size_bytes: file.size }),
    }),
  register: (t: string, batch: string, key: string, name: string) =>
    call<RegisterResult>(t, `/v1/client/batches/${batch}/files`, {
      method: "POST",
      body: JSON.stringify({ upload_key: key, file_name: name }),
    }),
  fileLink: (t: string, id: string, what: "download" | "report" | "word") =>
    call<{ url: string }>(
      t,
      what === "word" ? `/v1/client/files/${id}/download?format=docx` : `/v1/client/files/${id}/${what}`,
    ),
  archiveLink: (t: string, batch: string) => call<{ url: string }>(t, `/v1/client/batches/${batch}/archive`),
};
