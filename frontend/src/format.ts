/** A Hub tree URL whose untrusted parts are each encoded separately. */
export function hubTreeUrl(repoId: string, revision: string): string {
  return `${hubRepoUrl(repoId)}/tree/${encodeURIComponent(revision)}`;
}

/** A Hub repository URL whose untrusted parts are each encoded separately. */
export function hubRepoUrl(repoId: string): string {
  const encodedRepo = repoId
    .split("/")
    .map((part) => encodeURIComponent(part))
    .join("/");
  return `https://huggingface.com/${encodedRepo}`;
}

/** The archive directory name the backend derives from a repository id. */
export function dirNameFromRepoId(repoId: string): string {
  return repoId.replace(/\//g, "--");
}

/** The file's own name; the whole path stays behind a copy button. */
export function fileName(path: string): string {
  const name = path.split("/").at(-1) ?? "";
  return name === "" ? path : name;
}
