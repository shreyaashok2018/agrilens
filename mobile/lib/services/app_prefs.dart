/// Pre-login app preferences.
///
/// The language toggle exists before any profile does (login screen), so the
/// choice lives here until onboarding saves it into the FarmerProfile.
class AppPrefs {
  /// 'ta' | 'en' — chosen on the login screen, used as the onboarding default.
  static String language = 'ta';
}
