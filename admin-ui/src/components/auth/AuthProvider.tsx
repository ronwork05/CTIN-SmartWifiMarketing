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
import { fetchCurrentSession, logoutAdmin } from "@/lib/api-client";
import type { AdminSessionProfile } from "@/lib/types";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

interface AuthContextValue {
  status: AuthStatus;
  session: AdminSessionProfile | null;
  refreshSession: () => Promise<AdminSessionProfile | null>;
  setAuthenticatedSession: (profile: AdminSessionProfile) => void;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [session, setSession] = useState<AdminSessionProfile | null>(null);

  const refreshSession = useCallback(async (): Promise<AdminSessionProfile | null> => {
    try {
      const profile = await fetchCurrentSession();
      setSession(profile);
      setStatus("authenticated");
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

  const setAuthenticatedSession = useCallback((profile: AdminSessionProfile) => {
    setSession(profile);
    setStatus("authenticated");
  }, []);

  const signOut = useCallback(async () => {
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
      refreshSession,
      setAuthenticatedSession,
      signOut,
    }),
    [status, session, refreshSession, setAuthenticatedSession, signOut],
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
