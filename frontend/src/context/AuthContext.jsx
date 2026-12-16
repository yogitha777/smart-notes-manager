import { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  authApi,
  getStoredToken,
  setStoredToken,
  setUnauthorizedHandler,
  TOKEN_STORAGE_KEY,
} from "../api/client";
import { performSessionHydration } from "./sessionHydration.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [sessionError, setSessionError] = useState("");

  const clearLocalSession = useCallback(() => {
    setStoredToken(null);
    setUser(null);
    setSessionError("");
  }, []);

  const hydrateSession = useCallback(async () => {
    await performSessionHydration({
      getToken: getStoredToken,
      fetchCurrentUser: authApi.me,
      onAuthenticated: (currentUser) => {
        setUser(currentUser);
        setSessionError("");
      },
      onClearSession: clearLocalSession,
      onTransientError: (message) => {
        setSessionError(message);
      },
      onFinally: () => {
        setLoading(false);
      },
    });
  }, [clearLocalSession]);

  const retrySession = useCallback(async () => {
    setLoading(true);
    setSessionError("");
    await hydrateSession();
  }, [hydrateSession]);

  useEffect(() => {
    setUnauthorizedHandler(clearLocalSession);
    return () => setUnauthorizedHandler(null);
  }, [clearLocalSession]);

  useEffect(() => {
    hydrateSession();
  }, [hydrateSession]);

  useEffect(() => {
    const handleStorageChange = (event) => {
      if (event.key !== TOKEN_STORAGE_KEY) {
        return;
      }
      if (!event.newValue) {
        setUser(null);
        setSessionError("");
      } else {
        hydrateSession();
      }
    };

    window.addEventListener("storage", handleStorageChange);
    return () => window.removeEventListener("storage", handleStorageChange);
  }, [hydrateSession]);

  const login = async (email, password) => {
    const data = await authApi.login({ email, password });
    setStoredToken(data.access_token);
    setUser(data.user);
    setSessionError("");
    return data.user;
  };

  const logout = async () => {
    try {
      if (getStoredToken()) {
        await authApi.logout();
      }
    } catch {
      // Clear local session even if token already expired
    } finally {
      clearLocalSession();
    }
  };

  const refreshSession = (token, updatedUser) => {
    if (token) {
      setStoredToken(token);
    }
    if (updatedUser) {
      setUser(updatedUser);
    }
    setSessionError("");
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        sessionError,
        isAuthenticated: Boolean(user),
        login,
        logout,
        retrySession,
        clearLocalSession,
        setUser,
        refreshSession,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside an AuthProvider");
  }
  return ctx;
}
