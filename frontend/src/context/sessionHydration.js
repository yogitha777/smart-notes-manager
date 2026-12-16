/**
 * Hydrate the user session from a stored JWT token.
 * - Clears local session ONLY on HTTP 401 Unauthorized (invalid/expired/revoked token).
 * - Preserves the stored JWT on transient network, timeout, or 5xx server failures
 *   and reports a recoverable error without triggering retry loops.
 */
export async function performSessionHydration({
  getToken,
  fetchCurrentUser,
  onAuthenticated,
  onClearSession,
  onTransientError,
  onFinally,
}) {
  const token = getToken();
  if (!token) {
    onClearSession();
    onFinally?.();
    return { status: "unauthenticated" };
  }

  try {
    const currentUser = await fetchCurrentUser();
    onAuthenticated(currentUser);
    return { status: "authenticated", user: currentUser };
  } catch (err) {
    if (err?.status === 401) {
      onClearSession();
      return { status: "unauthorized" };
    }

    const message =
      err?.message ||
      "Unable to verify your session right now due to a temporary server or network issue.";
    onTransientError?.(message);
    return { status: "transient_error", message };
  } finally {
    onFinally?.();
  }
}
