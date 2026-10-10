import { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useSearchParams } from "react-router-dom";
import { HOME_IN_APP, pendingDestination, rememberDestination, useAuth, type AuthProblem } from "../auth";
import { Loading } from "../components/ui";

const COPY: Record<NonNullable<AuthProblem>, { lead: string; text: string; urgent: boolean }> = {
  not_invited: {
    lead: "This Google account isn't on the invitation list.",
    text: "Sign-in worked, but alakā is open only to people who were invited. Ask whoever invited you to add this email address, or try another account.",
    urgent: true,
  },
  failed: { lead: "Sign-in didn't go through.", text: "Nothing was changed. Please try again.", urgent: true },
  session_expired: { lead: "You were signed out.", text: "Your session ended, as it does after a while. Sign in again to continue.", urgent: false },
};

const BUTTON: Record<NonNullable<AuthProblem>, string> = {
  not_invited: "Use a different Google account", failed: "Try again", session_expired: "Sign in with Google",
};

/** Dev builds only: /sign-in?state=busy|not_invited|failed|session_expired shows that state without any auth. */
function previewState(search: URLSearchParams): "busy" | AuthProblem {
  if (!import.meta.env.DEV) return null;
  const s = search.get("state");
  return s === "busy" || s === "not_invited" || s === "failed" || s === "session_expired" ? s : null;
}

const GoogleG = () => (
  <svg className="google-g" viewBox="0 0 48 48" aria-hidden="true" focusable="false">
    <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
    <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
    <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
    <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
  </svg>
);

export default function SignIn() {
  const auth = useAuth();
  const { state } = useLocation();
  const [search] = useSearchParams();
  const preview = previewState(search);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const before = document.title;
    document.title = "Sign in · alakā";
    return () => { document.title = before; };
  }, []);

  if (!preview && auth.status === "loading") return <Loading />;
  if (!preview && auth.status === "signedIn") {
    const from = (state as { from?: string } | null)?.from;
    // Only ever return to a path inside the app.
    const fromOk = from && from.startsWith("/") && !from.startsWith("//") ? from : null;
    return <Navigate to={pendingDestination(true) ?? fromOk ?? HOME_IN_APP} replace />;
  }

  const problem: AuthProblem = preview ? (preview === "busy" ? null : preview) : auth.problem;
  const busy = preview === "busy" || pending;
  const copy = problem ? COPY[problem] : null;

  const start = async () => {
    if (busy) return;
    setPending(true);
    rememberDestination((state as { from?: string } | null)?.from);
    try { await auth.signIn({ chooseAccount: problem === "not_invited" }); } finally { setPending(false); }
  };

  return (
    <main className="entry">
      <div className="entry-sheet">
        <div className="entry-logo"><span className="emblem entry-emblem" aria-hidden="true" /></div>
        <p className="entry-name">alakā</p>
        <hr className="entry-rule" />
        <h1>Sign in</h1>
        <p className="entry-lede">alakā is private and open by invitation only. Sign in with the Google account your invitation was sent to.</p>
        <div className="entry-notice" aria-live="polite">
          {copy ? <p className={copy.urgent ? "entry-problem" : "entry-calm"}><strong>{copy.lead}</strong> {copy.text}</p> : null}
        </div>
        <button type="button" className="google-btn" onClick={() => void start()} disabled={busy} aria-busy={busy}>
          <span className="google-tile"><GoogleG /></span>
          {busy ? "Signing in…" : problem ? BUTTON[problem] : "Sign in with Google"}
        </button>
        <p className="entry-about"><Link to="/">What is alakā?</Link></p>
      </div>
    </main>
  );
}
