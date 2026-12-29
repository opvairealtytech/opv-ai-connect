export function GoogleSignInButton() {
  return (
    <button
      className="auth-google-button"
      disabled
      title="Google sign-in is not connected yet."
      type="button"
    >
      <span aria-hidden="true">G</span>
      Continue with Google <small>Coming soon</small>
    </button>
  );
}
