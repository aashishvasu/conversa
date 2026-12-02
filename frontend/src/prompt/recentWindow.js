// Memory and request assembly must cut the history at the same index: memory summarizes the turns before it, and the request sends the turns from it on verbatim.
export function recentWindowStart(turnCount, count) {
  return Math.max(0, turnCount - count)
}
