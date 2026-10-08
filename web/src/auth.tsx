import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

export interface AuthUser { name: string; email: string }
/** Why the visitor is looking at the sign-in page instead of the app. null when nothing went wrong. */
export type AuthProblem = "not_invited" | "failed" | "session_expired" | null;

interface AuthActions {
  /** Starts Google sign-in. `chooseAccount` asks Google to show the account picker instead of reusing the last account. */
  signIn: (options?: { chooseAccount?: boolean }) => Promise<void>;
  signOut: () => Promise<void>;
  problem: AuthProblem;
}
export type Auth = AuthActions & (
  | { status: "loading" }
  | { status: "signedOut" }
  | { status: "signedIn"; user: AuthUser }
);

const AuthContext = createContext<Auth | null>(null);

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("useAuth must be used inside <AuthProvider>");
  return auth;
}

const MOCK_USER: AuthUser = { name: "Demo User", email: "demo@example.com" };

/**
 * Mock implementation: no network. Signed in unless VITE_AUTH_MOCK=signedout.
 * The real provider (Google sign-in) replaces this body and keeps the `useAuth()` shape above.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(import.meta.env.VITE_AUTH_MOCK === "signedout" ? null : MOCK_USER);
  const signIn = useCallback(async () => { setUser(MOCK_USER); }, []);
  const signOut = useCallback(async () => { setUser(null); }, []);
  const value = useMemo<Auth>(
    () => (user ? { status: "signedIn", user, problem: null, signIn, signOut } : { status: "signedOut", problem: null, signIn, signOut }),
    [user, signIn, signOut],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

/** For tests and the real provider's own tests: supply a fixed auth value. */
export function AuthStub({ value, children }: { value: Auth; children: ReactNode }) {
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
