"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import {
  UNAUTHORIZED_EVENT_NAME,
  fetchCurrentSession,
  logoutAdmin,
} from "@/lib/api-client";
import type { AdminSessionProfile } from "@/lib/types";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

interface AuthContextValue {
  status: AuthStatus;
  session: AdminSessionProfile | null;
  isSigningOut: boolean;
  refreshSession: () => Promise<AdminSessionProfile | null>;
  setAuthenticatedSession: (profile: AdminSessionProfile) => void;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [session, setSession] = useState<AdminSessionProfile | null>(null);
  const [isSigningOut, setIsSigningOut] = useState(false);

  const refreshSession = useCallback(async (): Promise<AdminSessionProfile | null> => {
    try {
      const profile = await fetchCurrentSession();
      setSession(profile);
      setStatus("authenticated");
      setIsSigningOut(false);
      return profile;
    } catch {
      setSession(null);
      setStatus("unauthenticated");
      return null;
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetchCurrentSession()
      .then((profile) => {
        if (!active) return;
        setSession(profile);
        setStatus("authenticated");
        setIsSigningOut(false);
      })
      .catch(() => {
        if (!active) return;
        setSession(null);
        setStatus("unauthenticated");
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    function onUnauthorized() {
      setIsSigningOut(false);
      setSession(null);
      setStatus("unauthenticated");
    }
    window.addEventListener(UNAUTHORIZED_EVENT_NAME, onUnauthorized);
    return () => {
      window.removeEventListener(UNAUTHORIZED_EVENT_NAME, onUnauthorized);
    };
  }, []);

  const setAuthenticatedSession = useCallback((profile: AdminSessionProfile) => {
    setIsSigningOut(false);
    setSession(profile);
    setStatus("authenticated");
  }, []);

  const signOut = useCallback(async () => {
    setIsSigningOut(true);
    try {
      await logoutAdmin();
    } catch {
      // Clear local session state even if server already revoked/expired the session.
    } finally {
      setSession(null);
      setStatus("unauthenticated");
    }
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      session,
      isSigningOut,
      refreshSession,
      setAuthenticatedSession,
      signOut,
    }),
    [status, session, isSigningOut, refreshSession, setAuthenticatedSession, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside <AuthProvider>.");
  }
  return ctx;
}
