import { createContext, useCallback, useContext, useEffect, useState } from "react";
import {
  authApi,
  getStoredToken,
  setStoredToken,
  setUnauthorizedHandler,
  TOKEN_STORAGE_KEY,
} from "../api/client";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  const clearLocalSession = useCallback(() => {
    setStoredToken(null);
    setUser(null);
  }, []);

  const hydrateSession = useCallback(async () => {
    const token = getStoredToken();
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }

    try {
      const currentUser = await authApi.me();
      setUser(currentUser);
    } catch {
      clearLocalSession();
    } finally {
      setLoading(false);
    }
  }, [clearLocalSession]);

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
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        isAuthenticated: Boolean(user),
        login,
        logout,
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
