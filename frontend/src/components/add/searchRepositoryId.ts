const repositoryPart = /^[A-Za-z0-9._-]+$/u;

/**
 * Reduce a search term to the repository id it names directly.
 *
 * The Hub's own search does not find a repository by its full id, so an exact
 * `owner/name`, a Hub URL, or an `hf://` URL can still open that model's page.
 */
export function searchedRepositoryId(value: string): string | null {
  const query = value.trim();
  if (query === "" || /\s/u.test(query)) {
    return null;
  }

  if (query.includes("://")) {
    return repositoryIdFromUrl(query);
  }
  const parts = query.split("/");
  return parts.length === 2 ? repositoryIdFromParts(parts) : null;
}

function repositoryIdFromUrl(value: string): string | null {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }

  if (
    url.search !== "" ||
    url.hash !== "" ||
    url.username !== "" ||
    url.password !== "" ||
    url.port !== ""
  ) {
    return null;
  }

  const onHub = url.protocol === "https:" && url.hostname.toLowerCase() === "huggingface.co";
  if (onHub) {
    const [owner, name, tree, revision, ...rest] = url.pathname.slice(1).split("/").map(decode);
    if (rest.length > 0) {
      return null;
    }
    // Only the model page and its file tree name the same repository.
    if (tree !== undefined && (tree !== "tree" || revision === undefined || revision === "")) {
      return null;
    }
    return repositoryIdFromParts([owner ?? "", name ?? ""]);
  }

  const fromHubApp = url.protocol === "hf:" && url.hostname !== "";
  if (!fromHubApp || url.pathname.slice(1).includes("/")) {
    return null;
  }
  return repositoryIdFromParts([url.hostname, decode(url.pathname.slice(1))]);
}

function decode(part: string): string {
  try {
    return decodeURIComponent(part);
  } catch {
    return "";
  }
}

function repositoryIdFromParts(parts: readonly string[]): string | null {
  const [owner, name] = parts;
  if (
    owner === undefined ||
    name === undefined ||
    !repositoryPart.test(owner) ||
    !repositoryPart.test(name)
  ) {
    return null;
  }
  return `${owner}/${name}`;
}
