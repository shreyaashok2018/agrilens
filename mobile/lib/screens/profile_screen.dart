import 'dart:async';

import 'package:flutter/material.dart';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:cloud_firestore/cloud_firestore.dart';

import '../models/farmer_profile.dart';
import '../services/api_service.dart';
import '../services/app_events.dart';
import '../services/profile_service.dart';

/// Editable profile screen.
/// AppBar is owned by NavShell — this screen has no AppBar of its own.
class ProfileScreen extends StatefulWidget {
  final FarmerProfile profile;
  /// NavShell calls this when the profile is saved so it can update its state.
  final ValueChanged<FarmerProfile>? onProfileUpdated;
  /// NavShell calls this when the language toggle in the AppBar is tapped,
  /// so ProfileScreen can keep its UI in sync.
  final VoidCallback? onLanguageChanged;

  const ProfileScreen({
    super.key,
    required this.profile,
    this.onProfileUpdated,
    this.onLanguageChanged,
  });

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

/// Auto-save status shown as a small pill at the top of the screen.
enum _SaveStatus { idle, saving, saved, queued }

class _ProfileScreenState extends State<ProfileScreen> {
  late FarmerProfile _profile;

  final _nameCtrl    = TextEditingController();
  final _villageCtrl = TextEditingController();
  final _talukCtrl   = TextEditingController();
  final _sizeCtrl    = TextEditingController();
  final _customCropCtrl      = TextEditingController();
  final _customLivestockCtrl = TextEditingController();

  bool _deleting = false;

  // Auto-save: chip taps save immediately; typing saves after a short pause.
  _SaveStatus _saveStatus = _SaveStatus.idle;
  Timer? _debounce;
  Timer? _statusReset;
  bool _suspendAutosave = false; // guard while programmatically filling fields

  @override
  void initState() {
    super.initState();
    _syncFromWidget();
    for (final c in [_nameCtrl, _villageCtrl, _talukCtrl, _sizeCtrl]) {
      c.addListener(_onTextEdited);
    }
  }

  @override
  void didUpdateWidget(ProfileScreen old) {
    super.didUpdateWidget(old);
    if (!identical(widget.profile, _profile)) {
      // A genuinely different FarmerProfile object was passed in (e.g. after
      // AuthGate reloaded from Firestore). Sync everything so chips and text
      // fields reflect the new data.
      setState(_syncFromWidget);
    } else if (widget.profile.language != _profile.language) {
      // Language toggled from NavShell AppBar — same object, just update lang.
      setState(() => _profile.language = widget.profile.language);
    }
  }

  void _syncFromWidget() {
    _suspendAutosave  = true;
    _profile          = widget.profile;
    _nameCtrl.text    = _profile.name            ?? '';
    _villageCtrl.text = _profile.village          ?? '';
    _talukCtrl.text   = _profile.taluk            ?? '';
    _sizeCtrl.text    = _profile.farmSizeAcres?.toString() ?? '';
    _suspendAutosave  = false;
  }

  @override
  void dispose() {
    _debounce?.cancel();
    _statusReset?.cancel();
    _nameCtrl.dispose();
    _villageCtrl.dispose();
    _talukCtrl.dispose();
    _sizeCtrl.dispose();
    _customCropCtrl.dispose();
    _customLivestockCtrl.dispose();
    super.dispose();
  }

  // ── Auto-save ─────────────────────────────────────────────────────────────

  /// Typing: wait until the farmer pauses before saving (no save-per-keystroke).
  void _onTextEdited() {
    if (_suspendAutosave) return;
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 900), _autosave);
  }

  /// Chip taps and custom-item adds save immediately.
  void _autosaveNow() {
    _debounce?.cancel();
    _autosave();
  }

  Future<void> _autosave() async {
    _profile
      ..name          = _nameCtrl.text.trim().isEmpty ? null : _nameCtrl.text.trim()
      ..village       = _villageCtrl.text.trim().isEmpty ? null : _villageCtrl.text.trim()
      ..taluk         = _talukCtrl.text.trim().isEmpty ? null : _talukCtrl.text.trim()
      ..farmSizeAcres = double.tryParse(_sizeCtrl.text.trim())
      // Never revoke onboarding: a profile edit must not send the farmer back
      // through the setup wizard on their next launch. Missing info is handled
      // by the home-screen banner, not by re-onboarding.
      ..profileComplete = _profile.profileComplete || _profile.hasBasicInfo;

    setState(() => _saveStatus = _SaveStatus.saving);
    widget.onProfileUpdated?.call(_profile);

    // With Firestore offline persistence the write lands in the on-device
    // cache instantly; the future only completes once the SERVER confirms.
    // So: quick completion = synced; timeout = offline, safely queued on the
    // device and synced automatically when the network returns.
    var status = _SaveStatus.saved;
    try {
      await ProfileService.save(_profile)
          .timeout(const Duration(seconds: 3));
    } on TimeoutException {
      status = _SaveStatus.queued;
    } catch (_) {
      status = _SaveStatus.queued; // data is in the local cache either way
    }

    // Voicebot copy is best-effort; NavShell re-syncs it on next app launch.
    unawaited(ApiService()
        .syncProfile(_profile)
        .timeout(const Duration(seconds: 5), onTimeout: () {})
        .catchError((_) {}));

    AppEvents.log('profile_autosave',
        tag: status == _SaveStatus.queued ? 'offline_queued' : 'synced');

    if (!mounted) return;
    setState(() => _saveStatus = status);
    _statusReset?.cancel();
    _statusReset = Timer(const Duration(seconds: 3), () {
      if (mounted) setState(() => _saveStatus = _SaveStatus.idle);
    });
  }

  /// The small auto-save pill under the top of the list.
  Widget _saveStatusPill() {
    if (_saveStatus == _SaveStatus.idle) return const SizedBox(height: 0);
    final (icon, text, color) = switch (_saveStatus) {
      _SaveStatus.saving => (
          Icons.sync_rounded,
          _isTamil ? 'சேமிக்கிறது…' : 'Saving…',
          Colors.black45),
      _SaveStatus.saved => (
          Icons.check_circle_rounded,
          _isTamil ? 'சேமிக்கப்பட்டது' : 'Saved',
          const Color(0xFF2D6A4F)),
      _ => (
          Icons.cloud_off_rounded,
          _isTamil
              ? 'சேமிக்கப்பட்டது — இணையம் வந்ததும் ஒத்திசைக்கும்'
              : 'Saved on phone — will sync when online',
          Colors.orange.shade800),
    };
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(children: [
        Icon(icon, size: 15, color: color),
        const SizedBox(width: 6),
        Expanded(
          child: Text(text, style: TextStyle(fontSize: 12.5, color: color)),
        ),
      ]),
    );
  }

  bool get _isTamil => _profile.language == 'ta';

  Future<void> _deleteAccount() async {
    // Two-step confirmation
    final confirm1 = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(_isTamil ? 'கணக்கை நீக்கவா?' : 'Delete account?'),
        content: Text(
          _isTamil
              ? 'உங்கள் தகவல்கள் அனைத்தும் 30 நாட்களுக்குள் நிரந்தரமாக அழிக்கப்படும். '
                'இதை மாற்ற முடியாது.'
              : 'All your data will be permanently deleted within 30 days. '
                'This cannot be undone.',
          style: const TextStyle(fontSize: 14),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: Text(_isTamil ? 'ரத்து' : 'Cancel'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, true),
            style: TextButton.styleFrom(foregroundColor: Colors.red),
            child: Text(_isTamil ? 'தொடர்' : 'Continue'),
          ),
        ],
      ),
    );
    if (confirm1 != true || !mounted) return;

    final confirm2 = await showDialog<bool>(
      context: context,
      builder: (_) => AlertDialog(
        title: Text(
          _isTamil ? 'நிச்சயமாக நீக்கவா?' : 'Are you sure?',
          style: const TextStyle(color: Colors.red),
        ),
        content: Text(
          _isTamil
              ? 'இந்த செயல் திரும்ப பெற முடியாது. உங்கள் AgriLens கணக்கு '
                'மற்றும் அனைத்து தரவும் நீக்கப்படும்.'
              : 'This is irreversible. Your AgriLens account and all associated '
                'data will be deleted.',
          style: const TextStyle(fontSize: 14),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: Text(_isTamil ? 'ரத்து' : 'Cancel'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(context, true),
            style: ElevatedButton.styleFrom(backgroundColor: Colors.red),
            child: Text(_isTamil ? 'கணக்கை நீக்கு' : 'Delete account',
                style: const TextStyle(color: Colors.white)),
          ),
        ],
      ),
    );
    if (confirm2 != true || !mounted) return;

    setState(() => _deleting = true);

    final uid  = _profile.uid;
    final user = FirebaseAuth.instance.currentUser;

    try {
      // 1. Move GCS folder + trigger the deletion alert (must happen before
      //    auth deletion because the Firebase ID token becomes invalid after
      //    user.delete()). If this fails we MUST stop: proceeding would tell
      //    the farmer their data is gone while the GCS research data remains
      //    and no DELETION ALERT was ever logged — a DPDPA violation.
      await ApiService().deleteAccount(uid);
    } catch (e) {
      if (!mounted) return;
      setState(() => _deleting = false);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(_isTamil
            ? 'கணக்கை நீக்க முடியவில்லை. இணைய இணைப்பை சரிபார்த்து மீண்டும் முயற்சிக்கவும்.'
            : 'Could not delete your account. Check your connection and try again.'),
        backgroundColor: Colors.red.shade700,
        duration: const Duration(seconds: 4),
      ));
      return;
    }

    try {
      // 2. Delete Firestore profile doc
      await FirebaseFirestore.instance.collection('farmers').doc(uid).delete();
    } catch (_) {}

    try {
      // 3. Delete Firebase Auth user (invalidates token — do this last)
      await user?.delete();
    } on FirebaseAuthException catch (e) {
      if (e.code == 'requires-recent-login') {
        // Token too old — sign out instead; the doc is already deleted so
        // next sign-in will go through onboarding fresh
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(
            content: Text(
              _isTamil
                  ? 'கணக்கு தரவு நீக்கப்பட்டது. மீண்டும் உள்நுழைந்தால் புதிய கணக்கு உருவாகும்.'
                  : 'Account data deleted. Sign in again to create a fresh account.',
            ),
            duration: const Duration(seconds: 4),
          ));
        }
      }
    }

    // 4. Clear session + sign out → AuthGate sends to AuthScreen → re-registration = new UID
    ApiService().clearSession();
    await FirebaseAuth.instance.signOut();
  }

  // ── Custom crop add ───────────────────────────────────────────────────────

  void _addCustomCrop() {
    final v = _customCropCtrl.text.trim();
    if (v.isEmpty) return;
    setState(() {
      _profile.primaryCrops.add('custom:$v');
      _customCropCtrl.clear();
    });
    _autosaveNow();
  }

  void _addCustomLivestock() {
    final v = _customLivestockCtrl.text.trim();
    if (v.isEmpty) return;
    setState(() {
      _profile.primaryLivestock.add('custom:$v');
      _customLivestockCtrl.clear();
    });
    _autosaveNow();
  }

  // ── Build ─────────────────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final green = Theme.of(context).colorScheme.primary;

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(16, 16, 16, 32),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Auto-save indicator — every change saves itself; no Save button.
          _saveStatusPill(),

          // ── Personal info ─────────────────────────────────────────────────
          _sectionHeader(_isTamil ? 'தனிப்பட்ட தகவல்' : 'Personal Info',
                         _isTamil ? 'Personal Info' : 'தனிப்பட்ட தகவல்'),
          _card(children: [
            _field(_nameCtrl,
                _isTamil ? 'பெயர்' : 'Name',
                _isTamil ? 'உங்கள் பெயர்' : 'Your name',
                TextInputType.name),
            _field(_villageCtrl,
                _isTamil ? 'கிராமம்' : 'Village',
                _isTamil ? 'கிராமத்தின் பெயர்' : 'Village name',
                TextInputType.text),
            _field(_talukCtrl,
                _isTamil ? 'தாலுகா' : 'Taluk',
                _isTamil ? 'உதா: வேலூர்' : 'e.g. Vellore',
                TextInputType.text),
          ]),

          const SizedBox(height: 16),

          // ── Farm details ──────────────────────────────────────────────────
          _sectionHeader(_isTamil ? 'நிலம் பற்றிய தகவல்' : 'Farm Details',
                         _isTamil ? 'Farm Details' : 'நிலம் பற்றிய தகவல்'),
          _card(children: [
            _field(_sizeCtrl,
                _isTamil ? 'நிலத்தின் அளவு (ஏக்கர்)' : 'Farm size (acres)',
                _isTamil ? 'உதா: 2.5' : 'e.g. 2.5',
                const TextInputType.numberWithOptions(decimal: true)),
            const SizedBox(height: 12),
            Text(
              _isTamil ? 'மண் வகை (பல தேர்வு செய்யலாம்)' : 'Soil Type (select all that apply)',
              style: const TextStyle(
                  fontWeight: FontWeight.w600,
                  fontSize: 13,
                  color: Colors.black54),
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8, runSpacing: 8,
              children: kSoilTypes.map((e) {
                final sel = _profile.soilTypes.contains(e.$1);
                return FilterChip(
                  label: Text(e.$2, style: const TextStyle(fontSize: 12)),
                  selected: sel,
                  onSelected: (_) {
                    setState(() {
                      sel
                          ? _profile.soilTypes.remove(e.$1)
                          : _profile.soilTypes.add(e.$1);
                    });
                    _autosaveNow();
                  },
                  backgroundColor: Colors.grey.shade50,
                  selectedColor: const Color(0xFFD1F0D9),
                  checkmarkColor: green,
                  side: BorderSide(color: sel ? green : Colors.black12),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(20)),
                );
              }).toList(),
            ),
          ]),

          const SizedBox(height: 16),

          // ── Crops ─────────────────────────────────────────────────────────
          _sectionHeader(
              _isTamil ? 'பயிர்கள்' : 'Crops',
              _isTamil ? 'Crops' : 'பயிர்கள்'),
          _card(children: [
            Wrap(
              spacing: 8, runSpacing: 8,
              children: [
                ...kCrops.map((e) {
                  final sel = _profile.primaryCrops.contains(e.$1);
                  return FilterChip(
                    label: Text(e.$2, style: const TextStyle(fontSize: 12)),
                    selected: sel,
                    onSelected: (_) {
                      setState(() {
                        sel
                            ? _profile.primaryCrops.remove(e.$1)
                            : _profile.primaryCrops.add(e.$1);
                      });
                      _autosaveNow();
                    },
                    backgroundColor: Colors.grey.shade50,
                    selectedColor: const Color(0xFFD1F0D9),
                    checkmarkColor: green,
                    side: BorderSide(color: sel ? green : Colors.black12),
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(20)),
                  );
                }),
                // custom crops stored as 'custom:Name'
                ..._profile.primaryCrops
                    .where((k) => k.startsWith('custom:'))
                    .map((k) {
                  final label = k.substring(7);
                  return FilterChip(
                    label: Text('✏️ $label',
                        style: const TextStyle(fontSize: 12)),
                    selected: true,
                    onSelected: (_) {
                      setState(() => _profile.primaryCrops.remove(k));
                      _autosaveNow();
                    },
                    backgroundColor: Colors.amber.shade50,
                    selectedColor: const Color(0xFFD1F0D9),
                    checkmarkColor: green,
                    side: BorderSide(color: green.withOpacity(0.5)),
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(20)),
                  );
                }),
              ],
            ),
            const SizedBox(height: 12),
            // Add custom crop
            Row(children: [
              Expanded(
                child: TextField(
                  controller: _customCropCtrl,
                  onSubmitted: (_) => _addCustomCrop(),
                  textCapitalization: TextCapitalization.words,
                  decoration: InputDecoration(
                    hintText: _isTamil ? 'வேறு பயிர் சேர்க்க...' : 'Add another crop...',
                    filled: true,
                    fillColor: const Color(0xFFF8F8F5),
                    contentPadding: const EdgeInsets.symmetric(
                        horizontal: 12, vertical: 9),
                    border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(10),
                        borderSide: BorderSide.none),
                    enabledBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(10),
                        borderSide: const BorderSide(color: Colors.black12)),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              TextButton(
                onPressed: _addCustomCrop,
                child: Text(_isTamil ? '+ சேர்' : '+ Add',
                    style: TextStyle(color: green)),
              ),
            ]),
          ]),

          const SizedBox(height: 16),

          // ── Livestock ─────────────────────────────────────────────────────
          _sectionHeader(
              _isTamil ? 'கால்நடைகள்' : 'Livestock',
              _isTamil ? 'Livestock' : 'கால்நடைகள்'),
          _card(children: [
            Wrap(
              spacing: 8, runSpacing: 8,
              children: [
                ...kLivestock.map((e) {
                  final sel = _profile.primaryLivestock.contains(e.$1);
                  return FilterChip(
                    label: Text(e.$2, style: const TextStyle(fontSize: 12)),
                    selected: sel,
                    onSelected: (_) {
                      setState(() {
                        sel
                            ? _profile.primaryLivestock.remove(e.$1)
                            : _profile.primaryLivestock.add(e.$1);
                      });
                      _autosaveNow();
                    },
                    backgroundColor: Colors.grey.shade50,
                    selectedColor: const Color(0xFFD1F0D9),
                    checkmarkColor: green,
                    side: BorderSide(color: sel ? green : Colors.black12),
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(20)),
                  );
                }),
                ..._profile.primaryLivestock
                    .where((k) => k.startsWith('custom:'))
                    .map((k) {
                  final label = k.substring(7);
                  return FilterChip(
                    label: Text('✏️ $label',
                        style: const TextStyle(fontSize: 12)),
                    selected: true,
                    onSelected: (_) {
                      setState(() => _profile.primaryLivestock.remove(k));
                      _autosaveNow();
                    },
                    backgroundColor: Colors.amber.shade50,
                    selectedColor: const Color(0xFFD1F0D9),
                    checkmarkColor: green,
                    side: BorderSide(color: green.withOpacity(0.5)),
                    shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(20)),
                  );
                }),
              ],
            ),
            const SizedBox(height: 12),
            Row(children: [
              Expanded(
                child: TextField(
                  controller: _customLivestockCtrl,
                  onSubmitted: (_) => _addCustomLivestock(),
                  textCapitalization: TextCapitalization.words,
                  decoration: InputDecoration(
                    hintText: _isTamil
                        ? 'வேறு கால்நடை சேர்க்க...'
                        : 'Add another livestock...',
                    filled: true,
                    fillColor: const Color(0xFFF8F8F5),
                    contentPadding: const EdgeInsets.symmetric(
                        horizontal: 12, vertical: 9),
                    border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(10),
                        borderSide: BorderSide.none),
                    enabledBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(10),
                        borderSide: const BorderSide(color: Colors.black12)),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              TextButton(
                onPressed: _addCustomLivestock,
                child: Text(_isTamil ? '+ சேர்' : '+ Add',
                    style: TextStyle(color: green)),
              ),
            ]),
          ]),

          const SizedBox(height: 16),

          // ── Account ───────────────────────────────────────────────────────
          _sectionHeader(
              _isTamil ? 'கணக்கு' : 'Account',
              _isTamil ? 'Account' : 'கணக்கு'),
          _card(children: [
            Row(children: [
              const Icon(Icons.phone_rounded, size: 18, color: Colors.black38),
              const SizedBox(width: 8),
              Text(
                FirebaseAuth.instance.currentUser?.phoneNumber ?? '—',
                style: const TextStyle(fontSize: 14, color: Colors.black54),
              ),
            ]),
            const SizedBox(height: 16),
            OutlinedButton.icon(
              onPressed: () async {
                ApiService().clearSession();
                await FirebaseAuth.instance.signOut();
              },
              icon: const Icon(Icons.logout, size: 18),
              label: Text(_isTamil ? 'வெளியேறு (Sign out)' : 'Sign out'),
              style: OutlinedButton.styleFrom(
                foregroundColor: Colors.red.shade700,
                side: BorderSide(color: Colors.red.shade200),
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(10)),
              ),
            ),
            const SizedBox(height: 12),
            const Divider(height: 1, color: Color(0xFFEEEEEE)),
            const SizedBox(height: 12),
            _deleting
                ? const Center(
                    child: Padding(
                      padding: EdgeInsets.symmetric(vertical: 8),
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
                  )
                : TextButton.icon(
                    onPressed: _deleteAccount,
                    icon: const Icon(Icons.delete_forever_outlined, size: 17,
                        color: Colors.red),
                    label: Text(
                      _isTamil
                          ? 'கணக்கை நீக்கு'
                          : 'Delete account',
                      style: const TextStyle(color: Colors.red, fontSize: 13),
                    ),
                  ),
          ]),

        ],
      ),
    );
  }

  Widget _sectionHeader(String primary, String secondary) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(primary,
              style: const TextStyle(
                  fontSize: 15, fontWeight: FontWeight.bold)),
          Text(secondary,
              style: const TextStyle(fontSize: 11, color: Colors.black38)),
        ],
      ),
    );
  }

  Widget _card({required List<Widget> children}) {
    return Container(
      padding: const EdgeInsets.all(14),
      margin: const EdgeInsets.only(bottom: 4),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        boxShadow: [
          BoxShadow(
              color: Colors.black.withOpacity(0.05),
              blurRadius: 8,
              offset: const Offset(0, 2))
        ],
      ),
      child: Column(
          crossAxisAlignment: CrossAxisAlignment.start, children: children),
    );
  }

  Widget _field(TextEditingController ctrl, String label, String hint,
      TextInputType type) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: TextField(
        controller: ctrl,
        keyboardType: type,
        textCapitalization: TextCapitalization.words,
        decoration: InputDecoration(
          labelText: label,
          hintText: hint,
          filled: true,
          fillColor: const Color(0xFFF8F8F5),
          border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(10),
              borderSide: BorderSide.none),
          enabledBorder: OutlineInputBorder(
              borderRadius: BorderRadius.circular(10),
              borderSide: const BorderSide(color: Colors.black12)),
          contentPadding: const EdgeInsets.symmetric(
              horizontal: 14, vertical: 11),
        ),
      ),
    );
  }
}
