import {
  createAsyncThunk,
  createSlice,
  type PayloadAction,
} from "@reduxjs/toolkit";
import {
  bootstrapCsrf,
  changeRegistrationEmail as apiChangeRegistrationEmail,
  changeRegistrationPhone as apiChangeRegistrationPhone,
  getCurrentUser,
  isUnauthorized,
  logoutSession,
  refreshSession,
  requestLoginOtp as apiRequestLoginOtp,
  requestRegistrationOtp as apiRequestRegistrationOtp,
  requestRegistrationPhoneOtp as apiRequestRegistrationPhoneOtp,
  toAuthUser,
  verifyLoginOtp as apiVerifyLoginOtp,
  verifyRegistrationOtp as apiVerifyRegistrationOtp,
  type AuthTokenResponse,
  type AuthUser,
  type OtpChannel,
  type RegistrationRequest,
} from "@/features/auth/auth-api";

export type AuthFlow = "login" | "register";
type AuthPhase = "contact" | "code" | "pending";
type AuthStatus =
  "idle" | "requesting" | "verifying" | "restoring" | "signingOut";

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

function applyToken(state: AuthState, response: AuthTokenResponse) {
  state.accessToken = response.access_token;
  state.csrfToken = response.csrf_token;
}

export const requestRegistrationOtp = createAsyncThunk<
  string,
  RegistrationRequest,
  { rejectValue: string }
>("auth/requestRegistrationOtp", async (payload, { rejectWithValue }) => {
  try {
    return await apiRequestRegistrationOtp(payload);
  } catch (error) {
    return rejectWithValue(errorMessage(error));
  }
});

export const verifyRegistrationEmailOtp = createAsyncThunk<
  AuthTokenResponse,
  { challengeId: string; code: string },
  { state: { auth: AuthState }; rejectValue: string }
>(
  "auth/verifyRegistrationEmailOtp",
  async ({ challengeId, code }, { rejectWithValue }) => {
    if (!challengeId) return rejectWithValue("Request a new email code first.");
    try {
      return await apiVerifyRegistrationOtp(challengeId, code);
    } catch (error) {
      return rejectWithValue(errorMessage(error));
    }
  },
);

export const requestRegistrationPhoneOtp = createAsyncThunk<
  string,
  { countryCode: string; phoneNumber: string },
  { state: { auth: AuthState }; rejectValue: string }
>(
  "auth/requestRegistrationPhoneOtp",
  async ({ countryCode, phoneNumber }, { getState, rejectWithValue }) => {
    const accessToken = getState().auth.accessToken;
    if (!accessToken)
      return rejectWithValue("Verify your email before your phone.");

    try {
      return await apiRequestRegistrationPhoneOtp(
        accessToken,
        countryCode,
        phoneNumber,
      );
    } catch (error) {
      return rejectWithValue(errorMessage(error));
    }
  },
);

export const changeRegistrationEmail = createAsyncThunk<
  string,
  string,
  { state: { auth: AuthState }; rejectValue: string }
>(
  "auth/changeRegistrationEmail",
  async (email, { getState, rejectWithValue }) => {
    const challengeId = getState().auth.challengeId;
    if (!challengeId)
      return rejectWithValue("Request an email code before changing email.");
    try {
      return await apiChangeRegistrationEmail(challengeId, email);
    } catch (error) {
      return rejectWithValue(errorMessage(error));
    }
  },
);

export const changeRegistrationPhone = createAsyncThunk<
  string,
  { countryCode: string; phoneNumber: string },
  { state: { auth: AuthState }; rejectValue: string }
>(
  "auth/changeRegistrationPhone",
  async ({ countryCode, phoneNumber }, { getState, rejectWithValue }) => {
    const accessToken = getState().auth.accessToken;
    if (!accessToken)
      return rejectWithValue("Verify your email before changing phone.");
    try {
      return await apiChangeRegistrationPhone(
        accessToken,
        countryCode,
        phoneNumber,
      );
    } catch (error) {
      return rejectWithValue(errorMessage(error));
    }
  },
);

export const verifyRegistrationPhoneOtp = createAsyncThunk<
  { token: AuthTokenResponse; user: AuthUser },
  string,
  { state: { auth: AuthState }; rejectValue: string }
>(
  "auth/verifyRegistrationPhoneOtp",
  async (code, { getState, rejectWithValue }) => {
    const { accessToken, challengeId } = getState().auth;
    if (!accessToken || !challengeId) {
      return rejectWithValue("Request a new phone code before verifying.");
    }

    try {
      const token = await apiVerifyRegistrationOtp(
        challengeId,
        code,
        accessToken,
      );
      const user = toAuthUser(await getCurrentUser(token.access_token));
      return { token, user };
    } catch (error) {
      return rejectWithValue(errorMessage(error));
    }
  },
);

export const requestLoginOtp = createAsyncThunk<
  { challengeId: string | null; channel: OtpChannel },
  { channel: OtpChannel; value: string },
  { rejectValue: string }
>("auth/requestLoginOtp", async ({ channel, value }, { rejectWithValue }) => {
  try {
    const challengeId = await apiRequestLoginOtp(channel, value);
    return { challengeId, channel };
  } catch (error) {
    return rejectWithValue(errorMessage(error));
  }
});

export const verifyLoginOtp = createAsyncThunk<
  { token: AuthTokenResponse; user: AuthUser },
  string,
  { state: { auth: AuthState }; rejectValue: string }
>("auth/verifyLoginOtp", async (code, { getState, rejectWithValue }) => {
  const challengeId = getState().auth.challengeId;
  if (!challengeId) {
    return rejectWithValue(
      "The code could not be verified. Check it and try again.",
    );
  }

  try {
    const token = await apiVerifyLoginOtp(challengeId, code);
    const user = toAuthUser(await getCurrentUser(token.access_token));
    return { token, user };
  } catch (error) {
    return rejectWithValue(errorMessage(error));
  }
});

export const restoreSession = createAsyncThunk<
  { token: AuthTokenResponse; user: AuthUser } | null,
  void,
  { rejectValue: string; state: { auth: AuthState } }
>(
  "auth/restoreSession",
  async (_, { rejectWithValue }) => {
    try {
      const csrf = await bootstrapCsrf();
      const token = await refreshSession(csrf.csrf_token);
      const user = toAuthUser(await getCurrentUser(token.access_token));
      return { token, user };
    } catch (error) {
      if (isUnauthorized(error)) return null;
      return rejectWithValue(errorMessage(error));
    }
  },
  {
    condition: (_, { getState }) =>
      !getState().auth.sessionChecked && getState().auth.status !== "restoring",
  },
);

export const signOut = createAsyncThunk<
  void,
  void,
  { state: { auth: AuthState }; rejectValue: string }
>("auth/signOut", async (_, { getState, rejectWithValue }) => {
  const { accessToken, csrfToken } = getState().auth;
  if (!accessToken || !csrfToken) {
    return rejectWithValue("The session could not be securely signed out.");
  }

  try {
    await logoutSession(accessToken, csrfToken);
  } catch (error) {
    return rejectWithValue(errorMessage(error));
  }
});

const authSlice = createSlice({
  name: "auth",
  initialState,
  reducers: {
    setAuthFlow(state, action: PayloadAction<AuthFlow>) {
      if (state.user) return;
      state.challengeId = null;
      state.error = null;
      state.flow = action.payload;
      state.phase = "contact";
      if (state.status !== "restoring") state.status = "idle";
    },
    setSession(state, action: PayloadAction<AuthUser>) {
      state.user = action.payload;
      state.sessionChecked = true;
      state.error = null;
    },
    setRegistrationToken(state, action: PayloadAction<AuthTokenResponse>) {
      applyToken(state, action.payload);
      state.challengeId = null;
      state.channel = "phone";
      state.phase = "contact";
      state.status = "idle";
      state.error = null;
    },
    clearAuthError(state) {
      state.error = null;
    },
  },
  extraReducers(builder) {
    builder
      .addCase(requestRegistrationOtp.pending, (state) => {
        state.error = null;
        state.flow = "register";
        state.status = "requesting";
      })
      .addCase(requestRegistrationOtp.fulfilled, (state, action) => {
        state.challengeId = action.payload;
        state.channel = "email";
        state.phase = "code";
        state.status = "idle";
      })
      .addCase(requestRegistrationOtp.rejected, (state, action) => {
        state.error =
          action.payload ??
          action.error.message ??
          "Could not request an email code.";
        state.status = "idle";
      })
      .addCase(verifyRegistrationEmailOtp.pending, (state) => {
        state.error = null;
        state.status = "verifying";
      })
      .addCase(verifyRegistrationEmailOtp.fulfilled, (state, action) => {
        applyToken(state, action.payload);
        state.challengeId = null;
        state.channel = "phone";
        state.phase = "contact";
        state.status = "idle";
      })
      .addCase(verifyRegistrationEmailOtp.rejected, (state, action) => {
        state.error =
          action.payload ??
          action.error.message ??
          "Could not verify the email code.";
        state.status = "idle";
      })
      .addCase(requestRegistrationPhoneOtp.pending, (state) => {
        state.error = null;
        state.status = "requesting";
      })
      .addCase(requestRegistrationPhoneOtp.fulfilled, (state, action) => {
        state.challengeId = action.payload;
        state.phase = "code";
        state.status = "idle";
      })
      .addCase(requestRegistrationPhoneOtp.rejected, (state, action) => {
        state.error =
          action.payload ??
          action.error.message ??
          "Could not request a phone code.";
        state.status = "idle";
      })
      .addCase(changeRegistrationEmail.pending, (state) => {
        state.error = null;
        state.status = "requesting";
      })
      .addCase(changeRegistrationEmail.fulfilled, (state, action) => {
        state.challengeId = action.payload;
        state.channel = "email";
        state.phase = "code";
        state.status = "idle";
      })
      .addCase(changeRegistrationEmail.rejected, (state, action) => {
        state.error =
          action.payload ??
          action.error.message ??
          "Could not change the registration email.";
        state.status = "idle";
      })
      .addCase(changeRegistrationPhone.pending, (state) => {
        state.error = null;
        state.status = "requesting";
      })
      .addCase(changeRegistrationPhone.fulfilled, (state, action) => {
        state.challengeId = action.payload;
        state.channel = "phone";
        state.phase = "code";
        state.status = "idle";
      })
      .addCase(changeRegistrationPhone.rejected, (state, action) => {
        state.error =
          action.payload ??
          action.error.message ??
          "Could not change the mobile number.";
        state.status = "idle";
      })
      .addCase(verifyRegistrationPhoneOtp.pending, (state) => {
        state.error = null;
        state.status = "verifying";
      })
      .addCase(verifyRegistrationPhoneOtp.fulfilled, (state, action) => {
        applyToken(state, action.payload.token);
        state.user = action.payload.user;
        state.phase = "pending";
        state.sessionChecked = true;
        state.status = "idle";
      })
      .addCase(verifyRegistrationPhoneOtp.rejected, (state, action) => {
        state.error =
          action.payload ??
          action.error.message ??
          "Could not verify the phone code.";
        state.status = "idle";
      })
      .addCase(requestLoginOtp.pending, (state, action) => {
        state.challengeId = null;
        state.error = null;
        state.flow = "login";
        state.channel = action.meta.arg.channel;
        state.status = "requesting";
      })
      .addCase(requestLoginOtp.fulfilled, (state, action) => {
        state.challengeId = action.payload.challengeId;
        state.phase = "code";
        state.status = "idle";
      })
      .addCase(requestLoginOtp.rejected, (state, action) => {
        state.error =
          action.payload ??
          action.error.message ??
          "Could not request a sign-in code.";
        state.status = "idle";
      })
      .addCase(verifyLoginOtp.pending, (state) => {
        state.error = null;
        state.status = "verifying";
      })
      .addCase(verifyLoginOtp.fulfilled, (state, action) => {
        applyToken(state, action.payload.token);
        state.user = action.payload.user;
        state.phase =
          action.payload.user.onboardingStatus === "completed"
            ? "contact"
            : "pending";
        state.sessionChecked = true;
        state.status = "idle";
      })
      .addCase(verifyLoginOtp.rejected, (state, action) => {
        state.error =
          action.payload ??
          action.error.message ??
          "Could not verify the sign-in code.";
        state.status = "idle";
      })
      .addCase(restoreSession.pending, (state) => {
        state.error = null;
        state.status = "restoring";
      })
      .addCase(restoreSession.fulfilled, (state, action) => {
        if (action.payload) {
          applyToken(state, action.payload.token);
          state.user = action.payload.user;
        } else {
          state.accessToken = null;
          state.csrfToken = null;
          state.user = null;
        }
        state.sessionChecked = true;
        state.status = "idle";
      })
      .addCase(restoreSession.rejected, (state, action) => {
        state.error =
          action.payload ??
          action.error.message ??
          "Could not restore the session.";
        state.sessionChecked = true;
        state.status = "idle";
      })
      .addCase(signOut.pending, (state) => {
        state.error = null;
        state.status = "signingOut";
      })
      .addCase(signOut.fulfilled, () => initialState)
      .addCase(signOut.rejected, (state, action) => {
        state.error =
          action.payload ?? action.error.message ?? "Could not sign out.";
        state.status = "idle";
      });
  },
});

export const { clearAuthError, setAuthFlow, setRegistrationToken, setSession } =
  authSlice.actions;
export const authReducer = authSlice.reducer;
