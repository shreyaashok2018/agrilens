import 'package:flutter/material.dart';
import 'package:flutter/gestures.dart';
import 'package:firebase_auth/firebase_auth.dart';

import '../services/app_prefs.dart';
import '../services/profile_service.dart';

/// Phone OTP login — farmer enters mobile number, gets SMS OTP.
/// Consent checkbox (DPDPA 2023) must be accepted before OTP can be sent.
/// On successful sign-in, consent_given_at is stored in Firestore.
class AuthScreen extends StatefulWidget {
  const AuthScreen({super.key});

  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  final _phoneCtrl = TextEditingController();
  final _otpCtrl   = TextEditingController();
  bool _codeSent    = false;
  bool _loading     = false;
  bool _consentGiven = false;
  String? _verificationId;
  String? _error;

  // Language is selectable before login; carried into onboarding via AppPrefs.
  String _language = AppPrefs.language;
  bool get _isTamil => _language == 'ta';

  static const _green = Color(0xFF2D6A4F);

  void _toggleLanguage() {
    setState(() => _language = _language == 'ta' ? 'en' : 'ta');
    AppPrefs.language = _language;
  }

  Future<void> _sendOtp() async {
    if (!_consentGiven) {
      setState(() => _error = _isTamil
          ? 'தயவுசெய்து ஒப்புதல் பெட்டியை தேர்வு செய்யவும்.'
          : 'Please accept the consent to continue.');
      return;
    }
    final phone = _phoneCtrl.text.trim();
    if (phone.isEmpty) return;
    setState(() { _loading = true; _error = null; });

    await FirebaseAuth.instance.verifyPhoneNumber(
      phoneNumber: '+91$phone',
      timeout: const Duration(seconds: 60),
      verificationCompleted: (PhoneAuthCredential cred) async {
        // Auto-verified on some Android devices
        final result = await FirebaseAuth.instance.signInWithCredential(cred);
        if (result.user != null) {
          await ProfileService.saveConsentTimestamp(result.user!.uid);
        }
      },
      verificationFailed: (FirebaseAuthException e) {
        setState(() { _error = e.message; _loading = false; });
      },
      codeSent: (String verificationId, int? resendToken) {
        setState(() {
          _verificationId = verificationId;
          _codeSent = true;
          _loading  = false;
        });
      },
      codeAutoRetrievalTimeout: (_) {},
    );
  }

  Future<void> _verifyOtp() async {
    if (_verificationId == null) return;
    setState(() { _loading = true; _error = null; });
    try {
      final cred = PhoneAuthProvider.credential(
        verificationId: _verificationId!,
        smsCode: _otpCtrl.text.trim(),
      );
      final result = await FirebaseAuth.instance.signInWithCredential(cred);
      // Store consent timestamp — do this before AuthGate navigates away
      if (result.user != null) {
        await ProfileService.saveConsentTimestamp(result.user!.uid);
      }
      // AuthGate handles navigation
    } on FirebaseAuthException catch (e) {
      setState(() { _error = e.message; _loading = false; });
    }
  }

  /// Shows a modal bottom sheet with the full bilingual consent summary.
  void _showConsentSummary(BuildContext context) {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (_) => DraggableScrollableSheet(
        initialChildSize: 0.75,
        maxChildSize: 0.92,
        minChildSize: 0.4,
        expand: false,
        builder: (_, ctrl) => _ConsentSheet(scrollController: ctrl),
      ),
    );
  }

  @override
  void dispose() {
    _phoneCtrl.dispose();
    _otpCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final green = Theme.of(context).colorScheme.primary;

    return Scaffold(
      backgroundColor: const Color(0xFFF5F5F0),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 40),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const SizedBox(height: 24),
              // Logo / title + language toggle (usable before anything else)
              Row(children: [
                Icon(Icons.eco_rounded, color: green, size: 36),
                const SizedBox(width: 10),
                Text('AgriLens',
                  style: TextStyle(fontSize: 28, fontWeight: FontWeight.bold, color: green)),
                const Spacer(),
                GestureDetector(
                  onTap: _toggleLanguage,
                  child: AnimatedContainer(
                    duration: const Duration(milliseconds: 200),
                    padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 6),
                    decoration: BoxDecoration(
                      color: green.withOpacity(0.1),
                      border: Border.all(color: green.withOpacity(0.4)),
                      borderRadius: BorderRadius.circular(20),
                    ),
                    child: Text(
                      _isTamil ? 'தமிழ் | EN' : 'TA | Eng',
                      style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w700,
                          color: green,
                          letterSpacing: 0.5),
                    ),
                  ),
                ),
              ]),
              const SizedBox(height: 8),
              Text(
                _isTamil
                    ? 'வணக்கம்! உங்கள் தொலைபேசி எண்ணை கொடுங்கள்.'
                    : 'Welcome! Enter your mobile number to begin.',
                style: const TextStyle(fontSize: 15, color: Colors.black54)),
              const SizedBox(height: 32),

              if (!_codeSent) ...[
                // ── Consent checkbox ──────────────────────────────────────────
                Container(
                  decoration: BoxDecoration(
                    color: _consentGiven
                        ? const Color(0xFFEAF7EE)
                        : Colors.white,
                    border: Border.all(
                      color: _consentGiven ? _green : Colors.grey.shade300,
                      width: 1.5,
                    ),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: CheckboxListTile(
                    value: _consentGiven,
                    onChanged: (v) => setState(() {
                      _consentGiven = v ?? false;
                      if (_consentGiven) _error = null;
                    }),
                    activeColor: _green,
                    checkboxShape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(4),
                    ),
                    contentPadding:
                        const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                    title: RichText(
                      text: TextSpan(
                        style: const TextStyle(fontSize: 13, color: Colors.black87, height: 1.4),
                        children: _isTamil
                            ? [
                                const TextSpan(text: 'இந்த ஆய்வின் '),
                                TextSpan(
                                  text: 'தகவல் மற்றும் ஒப்புதல் விவரங்களை',
                                  style: const TextStyle(
                                    color: _green,
                                    decoration: TextDecoration.underline,
                                    fontWeight: FontWeight.w600,
                                  ),
                                  recognizer: TapGestureRecognizer()
                                    ..onTap = () => _showConsentSummary(context),
                                ),
                                const TextSpan(
                                    text: ' படித்தேன். AgriLens ஆய்வில் பங்கேற்க '),
                                const TextSpan(
                                  text: 'ஒப்புகிறேன்.',
                                  style: TextStyle(fontWeight: FontWeight.bold),
                                ),
                                const TextSpan(
                                  text:
                                      '\nI have read the consent info and agree to participate.',
                                  style: TextStyle(fontSize: 11.5, color: Colors.black45),
                                ),
                              ]
                            : [
                                const TextSpan(text: 'I have read the '),
                                TextSpan(
                                  text: 'study information and consent details',
                                  style: const TextStyle(
                                    color: _green,
                                    decoration: TextDecoration.underline,
                                    fontWeight: FontWeight.w600,
                                  ),
                                  recognizer: TapGestureRecognizer()
                                    ..onTap = () => _showConsentSummary(context),
                                ),
                                const TextSpan(text: ' and '),
                                const TextSpan(
                                  text: 'agree to participate',
                                  style: TextStyle(fontWeight: FontWeight.bold),
                                ),
                                const TextSpan(text: ' in the AgriLens study.'),
                                const TextSpan(
                                  text:
                                      '\nஆய்வு விவரங்களை படித்தேன்; பங்கேற்க ஒப்புகிறேன்.',
                                  style: TextStyle(fontSize: 11.5, color: Colors.black45),
                                ),
                              ],
                      ),
                    ),
                    controlAffinity: ListTileControlAffinity.leading,
                  ),
                ),
                const SizedBox(height: 20),

                // Phone number input
                TextField(
                  controller: _phoneCtrl,
                  keyboardType: TextInputType.phone,
                  maxLength: 10,
                  enabled: _consentGiven,
                  decoration: InputDecoration(
                    prefixText: '+91 ',
                    labelText: _isTamil
                        ? 'கைபேசி எண் (Mobile Number)'
                        : 'Mobile Number (கைபேசி எண்)',
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                    filled: true,
                    fillColor: _consentGiven ? Colors.white : Colors.grey.shade100,
                  ),
                ),
                const SizedBox(height: 16),
                SizedBox(
                  width: double.infinity,
                  height: 52,
                  child: ElevatedButton(
                    onPressed: (_loading || !_consentGiven) ? null : _sendOtp,
                    style: ElevatedButton.styleFrom(
                      backgroundColor: green,
                      foregroundColor: Colors.white,
                      disabledBackgroundColor: Colors.grey.shade300,
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12)),
                    ),
                    child: _loading
                        ? const CircularProgressIndicator(
                            color: Colors.white, strokeWidth: 2)
                        : Text(_isTamil ? 'OTP அனுப்பு' : 'Send OTP',
                            style: const TextStyle(fontSize: 16)),
                  ),
                ),
              ] else ...[
                // OTP input
                Text(
                  _isTamil
                      ? '${_phoneCtrl.text} க்கு OTP அனுப்பப்பட்டது'
                      : 'OTP sent to ${_phoneCtrl.text}',
                  style: const TextStyle(color: Colors.black54)),
                const SizedBox(height: 16),
                TextField(
                  controller: _otpCtrl,
                  keyboardType: TextInputType.number,
                  maxLength: 6,
                  decoration: InputDecoration(
                    labelText: 'OTP',
                    border:
                        OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
                    filled: true,
                    fillColor: Colors.white,
                  ),
                ),
                const SizedBox(height: 16),
                SizedBox(
                  width: double.infinity,
                  height: 52,
                  child: ElevatedButton(
                    onPressed: _loading ? null : _verifyOtp,
                    style: ElevatedButton.styleFrom(
                      backgroundColor: green,
                      foregroundColor: Colors.white,
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12)),
                    ),
                    child: _loading
                        ? const CircularProgressIndicator(
                            color: Colors.white, strokeWidth: 2)
                        : Text(_isTamil ? 'உள்நுழை' : 'Sign in',
                            style: const TextStyle(fontSize: 16)),
                  ),
                ),
                TextButton(
                  onPressed: () =>
                      setState(() { _codeSent = false; _otpCtrl.clear(); }),
                  child: Text(_isTamil ? 'எண்ணை மாற்று' : 'Change number'),
                ),
              ],

              if (_error != null) ...[
                const SizedBox(height: 16),
                Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                  decoration: BoxDecoration(
                    color: Colors.red.shade50,
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: Colors.red.shade200),
                  ),
                  child: Row(children: [
                    const Icon(Icons.error_outline,
                        color: Colors.red, size: 16),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(_error!,
                          style: const TextStyle(
                              color: Colors.red, fontSize: 12.5)),
                    ),
                  ]),
                ),
              ],

              const SizedBox(height: 32),
              Center(
                child: Text(
                  _isTamil
                      ? 'DPDPA 2023 — உங்கள் தனிப்பட்ட தகவல் பாதுகாப்பாக வைக்கப்படும்.'
                      : 'DPDPA 2023 — your personal data is kept safe.',
                  textAlign: TextAlign.center,
                  style: const TextStyle(fontSize: 11, color: Colors.black38),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// ── Consent summary sheet ─────────────────────────────────────────────────────

class _ConsentSheet extends StatelessWidget {
  final ScrollController scrollController;
  const _ConsentSheet({required this.scrollController});

  static const _green = Color(0xFF2D6A4F);

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: const BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      child: Column(
        children: [
          // Handle
          Container(
            margin: const EdgeInsets.only(top: 12, bottom: 8),
            width: 40, height: 4,
            decoration: BoxDecoration(
              color: Colors.grey.shade300,
              borderRadius: BorderRadius.circular(2),
            ),
          ),
          // Header
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
            child: Row(children: [
              const Icon(Icons.eco_rounded, color: _green, size: 22),
              const SizedBox(width: 8),
              const Expanded(
                child: Text('AgriLens — ஒப்புதல் சுருக்கம் / Consent Summary',
                  style: TextStyle(fontWeight: FontWeight.bold,
                      fontSize: 15, color: _green)),
              ),
              IconButton(
                icon: const Icon(Icons.close),
                onPressed: () => Navigator.pop(context),
              ),
            ]),
          ),
          const Divider(height: 1),
          // Scrollable content
          Expanded(
            child: ListView(
              controller: scrollController,
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 16),
              children: const [
                _SheetSection(
                  icon: Icons.science_outlined,
                  title: 'இந்த ஆய்வு பற்றி / About this study',
                  content:
                    'AgriLens என்பது வேலூர் மாவட்ட விவசாயிகளுக்கு தமிழில் குரல் வழி வேளாண் ஆலோசனை வழங்கும் ஆய்வு திட்டம். இது TDU Bengaluru Hackathon-ல் சமர்ப்பிக்கப்பட்டது. வணிக நோக்கமற்றது.\n\nAgriLens is a non-commercial research project providing voice-based agricultural advisory in Tamil to farmers in Vellore district.',
                ),
                _SheetSection(
                  icon: Icons.storage_outlined,
                  title: 'நாங்கள் சேகரிக்கும் தகவல் / What we collect',
                  content:
                    '• கைபேசி எண் (உள்நுழைவிற்கு மட்டும்)\n• பெயர், கிராமம், பயிர்கள், கால்நடை (விருப்பமானது)\n• உரையாடல் உரை — பெயர்/எண் நீக்கப்பட்ட பிறகு (ஆய்விற்காக)\n• குரல் மாற்றப்பட்ட (அடையாளம் நீக்கப்பட்ட) குரல் பதிவுகள் (ஆய்விற்காக)\n\n• Mobile number (login only)\n• Name, village, crops, livestock (optional)\n• Conversation text, after names/numbers are removed (for research)\n• Voice-disguised (de-identified) audio recordings (for research)',
                ),
                _SheetSection(
                  icon: Icons.mic_off_outlined,
                  title: 'குரல் பதிவு / Audio recordings',
                  content:
                    'உங்கள் அசல் குரல் எங்கும் சேமிக்கப்படுவதில்லை. சேமிப்பதற்கு முன், உங்கள் குரல் யாருடையது என அடையாளம் காண முடியாதபடி மாற்றப்படும் (குரல் மாறுவேடம்). இந்த மாற்றப்பட்ட பதிவுகள் மட்டுமே ஆய்வுக்காக பாதுகாப்பாக சேமிக்கப்படும்.\n\nYour original voice is never stored. Before saving, your voice is disguised so it cannot be recognised as yours (voice anonymisation). Only these disguised recordings are kept, securely, for research.',
                ),
                _SheetSection(
                  icon: Icons.shield_outlined,
                  title: 'உங்கள் உரிமைகள் / Your rights (DPDPA 2023)',
                  content:
                    '• எந்த நேரத்திலும் விலகலாம் (30 நாளில் தரவு அழிக்கப்படும்)\n• உங்கள் தரவை கோரலாம், திருத்தலாம், அழிக்கலாம்\n• புகார்: shreya@agrilens.org\n\n• Withdraw anytime (data deleted within 30 days)\n• Access, correct, or erase your data\n• Grievance: shreya@agrilens.org',
                ),
                _SheetSection(
                  icon: Icons.volunteer_activism_outlined,
                  title: 'பங்கேற்பு விருப்பமானது / Voluntary',
                  content:
                    'கட்டாயமில்லை. எந்த நேரத்திலும் விலகலாம். எந்த இழப்பும் ஏற்படாது.\n\nParticipation is entirely voluntary. You may stop at any time with no consequences.',
                ),
                SizedBox(height: 16),
                Text(
                  'DRAFT v1.0 — For ethics review by TDU Bengaluru.',
                  textAlign: TextAlign.center,
                  style: TextStyle(fontSize: 11, color: Colors.black38),
                ),
                SizedBox(height: 8),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _SheetSection extends StatelessWidget {
  final IconData icon;
  final String title;
  final String content;
  const _SheetSection({
    required this.icon,
    required this.title,
    required this.content,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 18),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            Icon(icon, size: 16, color: const Color(0xFF2D6A4F)),
            const SizedBox(width: 6),
            Expanded(
              child: Text(title,
                style: const TextStyle(
                  fontWeight: FontWeight.bold,
                  fontSize: 13,
                  color: Color(0xFF2D6A4F),
                )),
            ),
          ]),
          const SizedBox(height: 6),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: const Color(0xFFF5FAF7),
              borderRadius: BorderRadius.circular(8),
            ),
            child: Text(content,
              style: const TextStyle(fontSize: 13, height: 1.5,
                  color: Colors.black87)),
          ),
        ],
      ),
    );
  }
}
