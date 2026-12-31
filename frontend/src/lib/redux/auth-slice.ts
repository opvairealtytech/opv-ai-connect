import {
  createAsyncThunk,
  createSlice,
  type PayloadAction,
} from "@reduxjs/toolkit";
import {
  bootstrapCsrf,
  getCurrentUser,
  isUnauthorized,
  logoutAllSessions,
  logoutSession,
  refreshSession,
  requestLoginOtp as apiRequestLoginOtp,
  toAuthUser,
  verifyLoginOtp as apiVerifyLoginOtp,
  type AuthTokenResponse,
  type AuthUser,
  type OtpChannel,
  type UserProfile,
} from "@/features/auth/auth-api";

export type AuthFlow = "login" | "register";
type AuthPhase = "contact" | "code";
type AuthStatus =
  | "idle"
  | "requesting"
  | "verifying"
  | "restoring"
  | "signingOut";

type AuthState = {
  accessToken: string | null;
  challengeId: string | null;
  channel: OtpChannel;
  csrfToken: string | null;
  error: string | null;
  flow: AuthFlow;
  phase: AuthPhase;
  sessionChecked: boolean;
  status: AuthStatus;
  user: AuthUser | null;
};

const initialState: AuthState = {
  accessToken: null,
  challengeId: null,
  channel: "email",
  csrfToken: null,
  error: null,
  flow: "login",
  phase: "contact",
  sessionChecked: false,
  status: "idle",
  user: null,
};

function errorMessage(error: unknown): string {
  return error instanceof Error
    ? error.message
    : "The authentication request could not be completed.";
}

export const requestLoginOtp = createAsyncThunk<
  { challengeId: string; channel: OtpChannel },
  { channel: OtpChannel; value: string; countryCode?: string },
  { rejectValue: string }
>(
  "auth/requestLoginOtp",
  async ({ channel, value, countryCode }, { rejectWithValue }) => {
    try {
      const challenge = await apiRequestLoginOtp(channel, value, countryCode);
      return { challengeId: challenge.challenge_id, channel };
    } catch (error) {
      return rejectWithValue(errorMessage(error));
    }
  },
);

export const verifyLoginOtp = createAsyncThunk<
  { token: AuthTokenResponse; user: AuthUser },
  string,
  { state: { auth: AuthState }; rejectValue: string }
>("auth/verifyLoginOtp", async (code, { getState, rejectWithValue }) => {
  const challengeId = getState().auth.challengeId;
  if (!challengeId) {
    return rejectWithValue("Request a new verification code first.");
  }
  try {
    const token = await apiVerifyLoginOtp(challengeId, code);
    const profile = await getCurrentUser(token.access_token);
    return { token, user: toAuthUser(profile) };
  } catch (error) {
    return rejectWithValue(errorMessage(error));
  }
});

export const completeSessionWithToken = createAsyncThunk<
  { token: AuthTokenResponse; user: AuthUser },
  AuthTokenResponse,
  { rejectValue: string }
>("auth/completeSessionWithToken", async (token, { rejectWithValue }) => {
  try {
    const profile = await getCurrentUser(token.access_token);
    return { token, user: toAuthUser(profile) };
  } catch (error) {
    return rejectWithValue(errorMessage(error));
  }
});

export const restoreSession = createAsyncThunk<
  { token: AuthTokenResponse; user: AuthUser } | null,
  void,
  { state: { auth: AuthState }; rejectValue: string }
>(
  "auth/restoreSession",
  async (_, { rejectWithValue }) => {
    try {
      const { csrf_token } = await bootstrapCsrf();
      const token = await refreshSession(csrf_token);
      const profile = await getCurrentUser(token.access_token);
      return { token, user: toAuthUser(profile) };
    } catch (error) {
      if (isUnauthorized(error)) {
        return null;
      }
      return rejectWithValue(errorMessage(error));
    }
  },
  {
    condition: (_, { getState }) => {
      const { sessionChecked, status } = getState().auth;
      return !sessionChecked && status !== "restoring";
    },
  },
);

export const signOut = createAsyncThunk<
  void,
  void,
  { state: { auth: AuthState }; rejectValue: string }
>("auth/signOut", async (_, { getState, rejectWithValue }) => {
  const { accessToken, csrfToken } = getState().auth;
  if (!accessToken) return;
  try {
    const csrf = csrfToken ?? (await bootstrapCsrf()).csrf_token;
    await logoutSession(accessToken, csrf);
  } catch (error) {
    if (!isUnauthorized(error)) {
      return rejectWithValue(errorMessage(error));
    }
  }
});

export const signOutAllDevices = createAsyncThunk<
  void,
  void,
  { state: { auth: AuthState }; rejectValue: string }
>("auth/signOutAllDevices", async (_, { getState, rejectWithValue }) => {
  const { accessToken, csrfToken } = getState().auth;
  if (!accessToken) return;
  try {
    const csrf = csrfToken ?? (await bootstrapCsrf()).csrf_token;
    await logoutAllSessions(accessToken, csrf);
  } catch (error) {
    if (!isUnauthorized(error)) {
      return rejectWithValue(errorMessage(error));
    }
  }
});

export const authSlice = createSlice({
  name: "auth",
  initialState,
  reducers: {
    setAuthFlow(state, action: PayloadAction<AuthFlow>) {
      state.flow = action.payload;
      state.phase = "contact";
      state.challengeId = null;
      state.error = null;
    },
    clearAuthError(state) {
      state.error = null;
    },
    setSession(state, action: PayloadAction<AuthUser>) {
      state.user = action.payload;
      state.sessionChecked = true;
      state.error = null;
    },
    updateAuthUserFromProfile(state, action: PayloadAction<UserProfile>) {
      state.user = toAuthUser(action.payload);
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(requestLoginOtp.pending, (state) => {
        state.status = "requesting";
        state.error = null;
      })
      .addCase(requestLoginOtp.fulfilled, (state, action) => {
        state.status = "idle";
        state.challengeId = action.payload.challengeId;
        state.channel = action.payload.channel;
        state.phase = "code";
      })
      .addCase(requestLoginOtp.rejected, (state, action) => {
        state.status = "idle";
        state.error = action.payload ?? "Could not send verification code.";
      })
      .addCase(verifyLoginOtp.pending, (state) => {
        state.status = "verifying";
        state.error = null;
      })
      .addCase(verifyLoginOtp.fulfilled, (state, action) => {
        state.status = "idle";
        state.accessToken = action.payload.token.access_token;
        state.csrfToken = action.payload.token.csrf_token;
        state.user = action.payload.user;
        state.sessionChecked = true;
        state.phase = "contact";
        state.challengeId = null;
      })
      .addCase(verifyLoginOtp.rejected, (state, action) => {
        state.status = "idle";
        state.error = action.payload ?? "Could not verify your code.";
      })
      .addCase(completeSessionWithToken.fulfilled, (state, action) => {
        state.accessToken = action.payload.token.access_token;
        state.csrfToken = action.payload.token.csrf_token;
        state.user = action.payload.user;
        state.sessionChecked = true;
        state.error = null;
      })
      .addCase(restoreSession.pending, (state) => {
        state.status = "restoring";
      })
      .addCase(restoreSession.fulfilled, (state, action) => {
        state.status = "idle";
        state.sessionChecked = true;
        if (action.payload) {
          state.accessToken = action.payload.token.access_token;
          state.csrfToken = action.payload.token.csrf_token;
          state.user = action.payload.user;
        }
      })
      .addCase(restoreSession.rejected, (state) => {
        state.status = "idle";
        state.sessionChecked = true;
      })
      .addCase(signOut.pending, (state) => {
        state.status = "signingOut";
        state.error = null;
      })
      .addCase(signOut.fulfilled, (state) => {
        state.status = "idle";
        state.accessToken = null;
        state.csrfToken = null;
        state.user = null;
        state.challengeId = null;
        state.phase = "contact";
      })
      .addCase(signOut.rejected, (state, action) => {
        state.status = "idle";
        state.error = action.payload ?? "Could not sign out.";
      })
      .addCase(signOutAllDevices.pending, (state) => {
        state.status = "signingOut";
        state.error = null;
      })
      .addCase(signOutAllDevices.fulfilled, (state) => {
        state.status = "idle";
        state.accessToken = null;
        state.csrfToken = null;
        state.user = null;
        state.challengeId = null;
        state.phase = "contact";
      })
      .addCase(signOutAllDevices.rejected, (state, action) => {
        state.status = "idle";
        state.error = action.payload ?? "Could not sign out all devices.";
      });
  },
});

export const {
  clearAuthError,
  setAuthFlow,
  setSession,
  updateAuthUserFromProfile,
} = authSlice.actions;

export const authReducer = authSlice.reducer;
