/**
 * Upgrade Spotify / Deezer thumbnail URLs for crisp Retina displays:
 * - Spotify CDN: 00004851 (64px) / 00001e02 (300px) -> 0000b273 (640px)
 * - Deezer CDN:  250x250 -> 500x500 (guaranteed on all Deezer cover hashes)
 */
export function hiResCover(url) {
  if (!url || typeof url !== "string") return url;
  if (url.includes("i.scdn.co/image/ab67616d")) {
    return url
      .replace("ab67616d00004851", "ab67616d0000b273")
      .replace("ab67616d00001e02", "ab67616d0000b273");
  }
  if (url.includes("dzcdn.net/images/cover/")) {
    return url.replace("/250x250-", "/500x500-");
  }
  return url;
}
