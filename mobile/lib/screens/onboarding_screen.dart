import 'dart:async';

import 'package:flutter/material.dart';

import '../models/farmer_profile.dart';
import '../services/api_service.dart';
import '../services/app_events.dart';
import '../services/app_prefs.dart';
import '../services/profile_service.dart';

/// First-time setup wizard — 4 steps.
///   Step 1: Personal info (name, village, taluk)
///   Step 2: Farm details (size, soil type)
///   Step 3: Crops grown (chips + custom add-more)
///   Step 4: Livestock reared (chips + custom add-more) + language
///
/// A language toggle is always visible in the header so farmers can
/// switch before filling in anything.
class OnboardingScreen extends StatefulWidget {
  final String uid;
  const OnboardingScreen({super.key, required this.uid});

  @override
  State<OnboardingScreen> createState() => _OnboardingScreenState();
}

class _OnboardingScreenState extends State<OnboardingScreen> {
  final _pageCtrl = PageController();
  late FarmerProfile _profile;

  // Step 1
  final _nameCtrl    = TextEditingController();
  final _villageCtrl = TextEditingController();
  final _talukCtrl   = TextEditingController();

  // Step 2 — multiple soil types allowed (farms often straddle types)
  final _sizeCtrl = TextEditingController();
  final Set<String> _selectedSoils = {};

  // Step 3 — crops
  final Set<String> _selectedCrops = {};
  final _customCropCtrl = TextEditingController();
  final List<String> _customCrops = []; // user-typed crop names

  // Step 4 — livestock + language
  final Set<String> _selectedLivestock = {};
  final _customLivestockCtrl = TextEditingController();
  final List<String> _customLivestock = [];
  // Default to whatever the farmer chose on the login screen.
  String _language = AppPrefs.language;

  bool _saving = false;
  int  _page   = 0;
  // Set when Next is tapped on an invalid page, so the farmer always gets
  // visible feedback instead of a silently dead button.
  bool _showValidationError = false;

  bool get _isTamil => _language == 'ta';

  final DateTime _startedAt = DateTime.now();

  @override
  void initState() {
    super.initState();
    _profile = FarmerProfile.empty(widget.uid);
  }

  @override
  void dispose() {
    _pageCtrl.dispose();
    _nameCtrl.dispose();
    _villageCtrl.dispose();
    _talukCtrl.dispose();
    _sizeCtrl.dispose();
    _customCropCtrl.dispose();
    _customLivestockCtrl.dispose();
    super.dispose();
  }

  void _next() {
    _pageCtrl.nextPage(
        duration: const Duration(milliseconds: 350), curve: Curves.easeInOut);
    setState(() { _page++; _showValidationError = false; });
  }

  void _back() {
    _pageCtrl.previousPage(
        duration: const Duration(milliseconds: 300), curve: Curves.easeInOut);
    setState(() { _page--; _showValidationError = false; });
  }

  void _toggleLanguage() => setState(() {
        _language = _language == 'ta' ? 'en' : 'ta';
      });

  void _addCustomCrop() {
    final v = _customCropCtrl.text.trim();
    if (v.isEmpty) return;
    setState(() {
      _customCrops.add(v);
      _selectedCrops.add('custom:$v');
      _customCropCtrl.clear();
    });
  }

  void _addCustomLivestock() {
    final v = _customLivestockCtrl.text.trim();
    if (v.isEmpty) return;
    setState(() {
      _customLivestock.add(v);
      _selectedLivestock.add('custom:$v');
      _customLivestockCtrl.clear();
    });
  }

  Future<void> _finish() async {
    setState(() => _saving = true);

    final allCrops = [
      ..._selectedCrops.where((k) => !k.startsWith('custom:')),
      ..._customCrops.where((c) => _selectedCrops.contains('custom:$c')),
    ];
    final allLivestock = [
      ..._selectedLivestock.where((k) => !k.startsWith('custom:')),
      ..._customLivestock.where((c) => _selectedLivestock.contains('custom:$c')),
    ];

    _profile
      ..name             = _nameCtrl.text.trim()
      ..village          = _villageCtrl.text.trim().isEmpty ? null : _villageCtrl.text.trim()
      ..taluk            = _talukCtrl.text.trim().isEmpty   ? null : _talukCtrl.text.trim()
      ..farmSizeAcres    = double.tryParse(_sizeCtrl.text.trim())
      ..soilTypes        = _selectedSoils.toList()
      ..primaryCrops     = allCrops
      ..primaryLivestock = allLivestock
      ..language         = _language
      ..profileComplete  = true;

    // With Firestore offline persistence the write is safe on-device the
    // moment it's made; the future only completes when the SERVER confirms.
    // Offline (common on rural farms) that confirmation may take minutes —
    // don't trap the farmer on a spinner: after a short wait, proceed. The
    // profile is queued locally and syncs automatically when signal returns.
    try {
      await ProfileService.save(_profile).timeout(const Duration(seconds: 4));
    } on TimeoutException {
      // Offline — locally saved and queued; carry on.
    } catch (_) {
      if (!mounted) return;
      setState(() => _saving = false);
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(_isTamil
            ? 'சேமிக்க முடியவில்லை. மீண்டும் முயற்சிக்கவும்.'
            : 'Could not save. Please try again.'),
        backgroundColor: Colors.red.shade700,
      ));
      return;
    }

    // Voicebot sync is best-effort — Firestore is the source of truth.
    try {
      await ApiService().syncProfile(_profile).timeout(
            const Duration(seconds: 5),
            onTimeout: () {},
          );
    } catch (_) {}

    AppEvents.log('onboarding_done',
        ms: DateTime.now().difference(_startedAt).inMilliseconds,
        n: _profile.primaryCrops.length);

    if (!mounted) return;
    setState(() => _saving = false);

    Navigator.of(context).pushReplacementNamed('/home', arguments: {
      'profile': _profile,
      'firstRun': true,
    });
  }

  bool get _step1Valid => _nameCtrl.text.trim().isNotEmpty;
  bool get _step3Valid => _selectedCrops.isNotEmpty || _customCrops.isNotEmpty;

  // ── Build ─────────────────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final green = Theme.of(context).colorScheme.primary;
    final total = 4;

    return Scaffold(
      backgroundColor: const Color(0xFFF5F5F0),
      body: SafeArea(
        child: Column(
          children: [
            // ── Header ──────────────────────────────────────────────────────
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 16, 20, 0),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(children: [
                    Icon(Icons.eco_rounded, color: green, size: 26),
                    const SizedBox(width: 8),
                    Text('AgriLens',
                        style: TextStyle(
                            fontSize: 20,
                            fontWeight: FontWeight.bold,
                            color: green)),
                    const Spacer(),
                    // Language toggle — always accessible
                    GestureDetector(
                      onTap: _toggleLanguage,
                      child: AnimatedContainer(
                        duration: const Duration(milliseconds: 200),
                        padding: const EdgeInsets.symmetric(
                            horizontal: 10, vertical: 6),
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
                              color: green),
                        ),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Text('${_page + 1} / $total',
                        style: const TextStyle(
                            color: Colors.black38, fontSize: 12)),
                  ]),
                  const SizedBox(height: 10),
                  LinearProgressIndicator(
                    value: (_page + 1) / total,
                    backgroundColor: Colors.black12,
                    color: green,
                    minHeight: 4,
                    borderRadius: BorderRadius.circular(2),
                  ),
                ],
              ),
            ),

            // ── Pages ────────────────────────────────────────────────────────
            Expanded(
              child: PageView(
                controller: _pageCtrl,
                physics: const NeverScrollableScrollPhysics(),
                children: [
                  _Step1(
                    isTamil: _isTamil,
                    nameCtrl: _nameCtrl,
                    villageCtrl: _villageCtrl,
                    talukCtrl: _talukCtrl,
                    onChanged: () => setState(() {}),
                  ),
                  _Step2(
                    isTamil: _isTamil,
                    sizeCtrl: _sizeCtrl,
                    selectedSoils: _selectedSoils,
                    onSoilToggled: (k) => setState(() {
                      _selectedSoils.contains(k)
                          ? _selectedSoils.remove(k)
                          : _selectedSoils.add(k);
                    }),
                  ),
                  _Step3(
                    isTamil: _isTamil,
                    selected: _selectedCrops,
                    customCrops: _customCrops,
                    customCtrl: _customCropCtrl,
                    onToggle: (k) => setState(() {
                      _selectedCrops.contains(k)
                          ? _selectedCrops.remove(k)
                          : _selectedCrops.add(k);
                    }),
                    onAddCustom: _addCustomCrop,
                    onCustomChanged: () => setState(() {}),
                  ),
                  _Step4(
                    isTamil: _isTamil,
                    selected: _selectedLivestock,
                    customLivestock: _customLivestock,
                    customCtrl: _customLivestockCtrl,
                    onToggle: (k) => setState(() {
                      _selectedLivestock.contains(k)
                          ? _selectedLivestock.remove(k)
                          : _selectedLivestock.add(k);
                    }),
                    onAddCustom: _addCustomLivestock,
                    onCustomChanged: () => setState(() {}),
                    language: _language,
                    onLanguageChanged: (v) => setState(() => _language = v),
                  ),
                ],
              ),
            ),

            // ── Bottom CTA ───────────────────────────────────────────────────
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 0, 20, 24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  SizedBox(
                    width: double.infinity,
                    height: 52,
                    child: ElevatedButton(
                      onPressed: _saving ? null : () {
                        if (_page == 3) {
                          _finish();
                          return;
                        }
                        // Required steps: name (page 0), ≥1 crop (page 2).
                        final blocked = (_page == 0 && !_step1Valid) ||
                                        (_page == 2 && !_step3Valid);
                        if (blocked) {
                          setState(() => _showValidationError = true);
                          return;
                        }
                        _next();
                      },
                      style: ElevatedButton.styleFrom(
                        backgroundColor: green,
                        foregroundColor: Colors.white,
                        shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14)),
                      ),
                      child: _saving
                          ? const CircularProgressIndicator(
                              color: Colors.white, strokeWidth: 2)
                          : Text(
                              _page == 3
                                  ? (_isTamil ? 'தொடங்கலாம்! 🌱' : 'Let\'s Start! 🌱')
                                  : (_isTamil ? 'அடுத்து →' : 'Next →'),
                              style: const TextStyle(
                                  fontSize: 16, fontWeight: FontWeight.w600),
                            ),
                    ),
                  ),
                  if (_showValidationError && _page == 0 && !_step1Valid)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Text(
                        _isTamil
                            ? 'தொடர உங்கள் பெயரை உள்ளிடவும்.'
                            : 'Please enter your name to continue.',
                        style: const TextStyle(color: Colors.red, fontSize: 13),
                      ),
                    ),
                  if (_showValidationError && _page == 2 && !_step3Valid)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Text(
                        _isTamil
                            ? 'தொடர குறைந்தது ஒரு பயிர் தேர்வு செய்யவும்.'
                            : 'Please select at least one crop to continue.',
                        style: const TextStyle(color: Colors.red, fontSize: 13),
                      ),
                    ),
                  if (_page > 0)
                    TextButton(
                      onPressed: _back,
                      child: Text(
                        _isTamil ? '← பின்னால்' : '← Back',
                        style: const TextStyle(color: Colors.black38),
                      ),
                    ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

// ── Step 1 — Personal info ────────────────────────────────────────────────────

class _Step1 extends StatelessWidget {
  final bool isTamil;
  final TextEditingController nameCtrl, villageCtrl, talukCtrl;
  final VoidCallback onChanged;

  const _Step1({
    required this.isTamil,
    required this.nameCtrl,
    required this.villageCtrl,
    required this.talukCtrl,
    required this.onChanged,
  });

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(20, 28, 20, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            isTamil ? 'உங்களை பற்றி சொல்லுங்கள்' : 'Tell us about yourself',
            style: const TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 4),
          Text(
            isTamil ? 'Tell us about yourself' : 'உங்களை பற்றி சொல்லுங்கள்',
            style: const TextStyle(fontSize: 13, color: Colors.black38),
          ),
          const SizedBox(height: 28),
          _field(nameCtrl,
              isTamil ? 'பெயர் *' : 'Name *',
              isTamil ? 'உங்கள் பெயர்' : 'Your name',
              TextInputType.name,
              onChanged),
          const SizedBox(height: 14),
          _field(villageCtrl,
              isTamil ? 'கிராமம்' : 'Village',
              isTamil ? 'உங்கள் கிராமத்தின் பெயர்' : 'Your village name',
              TextInputType.text,
              onChanged),
          const SizedBox(height: 14),
          _field(talukCtrl,
              isTamil ? 'தாலுகா' : 'Taluk',
              isTamil ? 'உதா: வேலூர், காட்பாடி' : 'e.g. Vellore, Katpadi',
              TextInputType.text,
              onChanged),
          const SizedBox(height: 8),
          Text(
            isTamil ? '* கட்டாயமான தகவல்' : '* Required field',
            style: const TextStyle(fontSize: 11, color: Colors.black38),
          ),
        ],
      ),
    );
  }

  Widget _field(TextEditingController ctrl, String label, String hint,
      TextInputType type, VoidCallback onChange) {
    return TextField(
      controller: ctrl,
      keyboardType: type,
      textCapitalization: TextCapitalization.words,
      onChanged: (_) => onChange(),
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        filled: true,
        fillColor: Colors.white,
        border: OutlineInputBorder(
            borderRadius: BorderRadius.circular(12),
            borderSide: BorderSide.none),
        enabledBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(12),
            borderSide: const BorderSide(color: Colors.black12)),
      ),
    );
  }
}

// ── Step 2 — Farm details ─────────────────────────────────────────────────────

class _Step2 extends StatelessWidget {
  final bool isTamil;
  final TextEditingController sizeCtrl;
  final Set<String> selectedSoils;
  final ValueChanged<String> onSoilToggled;

  const _Step2({
    required this.isTamil,
    required this.sizeCtrl,
    required this.selectedSoils,
    required this.onSoilToggled,
  });

  @override
  Widget build(BuildContext context) {
    final green = Theme.of(context).colorScheme.primary;
    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(20, 28, 20, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            isTamil ? 'நிலம் பற்றிய விவரங்கள்' : 'Farm Details',
            style: const TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 4),
          Text(
            isTamil ? 'Farm details (optional — skip if unknown)'
                    : 'நிலம் பற்றிய தகவல் (விரும்பினால் தவிர்க்கலாம்)',
            style: const TextStyle(fontSize: 13, color: Colors.black38),
          ),
          const SizedBox(height: 28),
          TextField(
            controller: sizeCtrl,
            keyboardType:
                const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(
              labelText: isTamil ? 'நிலத்தின் அளவு (ஏக்கர்)' : 'Farm size (acres)',
              hintText: isTamil ? 'உதா: 2.5' : 'e.g. 2.5',
              suffixText: 'acres',
              filled: true,
              fillColor: Colors.white,
              border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(12),
                  borderSide: BorderSide.none),
              enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(12),
                  borderSide: const BorderSide(color: Colors.black12)),
            ),
          ),
          const SizedBox(height: 20),
          Text(
            isTamil ? 'மண் வகை (பல தேர்வு செய்யலாம்)' : 'Soil Type (select all that apply)',
            style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
          ),
          const SizedBox(height: 12),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: kSoilTypes.map((e) {
              final sel = selectedSoils.contains(e.$1);
              return FilterChip(
                label: Text(e.$2, style: const TextStyle(fontSize: 13)),
                selected: sel,
                onSelected: (_) => onSoilToggled(e.$1),
                backgroundColor: Colors.white,
                selectedColor: const Color(0xFFD1F0D9),
                checkmarkColor: green,
                side: BorderSide(
                    color: sel ? green : Colors.black12),
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(20)),
              );
            }).toList(),
          ),
        ],
      ),
    );
  }
}

// ── Step 3 — Crops ────────────────────────────────────────────────────────────

class _Step3 extends StatelessWidget {
  final bool isTamil;
  final Set<String> selected;
  final List<String> customCrops;
  final TextEditingController customCtrl;
  final ValueChanged<String> onToggle;
  final VoidCallback onAddCustom;
  final VoidCallback onCustomChanged;

  const _Step3({
    required this.isTamil,
    required this.selected,
    required this.customCrops,
    required this.customCtrl,
    required this.onToggle,
    required this.onAddCustom,
    required this.onCustomChanged,
  });

  @override
  Widget build(BuildContext context) {
    final green = Theme.of(context).colorScheme.primary;
    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(20, 28, 20, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            isTamil ? 'நீங்கள் பயிரிடும் பயிர்கள்' : 'Crops You Grow',
            style: const TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 4),
          Text(
            isTamil ? 'Select all that apply *' : 'அனைத்தையும் தேர்வு செய்யவும் *',
            style: const TextStyle(fontSize: 13, color: Colors.black38),
          ),
          const SizedBox(height: 20),
          // Predefined crops
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: kCrops.map((e) {
              final isSel = selected.contains(e.$1);
              return FilterChip(
                label: Text(e.$2, style: const TextStyle(fontSize: 13)),
                selected: isSel,
                onSelected: (_) => onToggle(e.$1),
                backgroundColor: Colors.white,
                selectedColor: const Color(0xFFD1F0D9),
                checkmarkColor: green,
                side: BorderSide(color: isSel ? green : Colors.black12),
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(20)),
              );
            }).toList(),
          ),
          // Custom crops already added
          if (customCrops.isNotEmpty) ...[
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: customCrops.map((c) {
                final k = 'custom:$c';
                final isSel = selected.contains(k);
                return FilterChip(
                  label: Text('✏️ $c', style: const TextStyle(fontSize: 13)),
                  selected: isSel,
                  onSelected: (_) => onToggle(k),
                  backgroundColor: Colors.amber.shade50,
                  selectedColor: const Color(0xFFD1F0D9),
                  checkmarkColor: green,
                  side: BorderSide(
                      color: isSel ? green : Colors.amber.shade200),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(20)),
                );
              }).toList(),
            ),
          ],
          const SizedBox(height: 20),
          // Add custom
          Text(
            isTamil ? 'வேறு பயிர் சேர்க்கவும்' : 'Add another crop',
            style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
          ),
          const SizedBox(height: 8),
          Row(children: [
            Expanded(
              child: TextField(
                controller: customCtrl,
                onChanged: (_) => onCustomChanged(),
                onSubmitted: (_) => onAddCustom(),
                textCapitalization: TextCapitalization.words,
                decoration: InputDecoration(
                  hintText: isTamil ? 'பயிர் பெயரை தட்டச்சு செய்யவும்' : 'Type crop name',
                  filled: true,
                  fillColor: Colors.white,
                  contentPadding: const EdgeInsets.symmetric(
                      horizontal: 14, vertical: 10),
                  border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: BorderSide.none),
                  enabledBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: const BorderSide(color: Colors.black12)),
                ),
              ),
            ),
            const SizedBox(width: 8),
            ElevatedButton(
              onPressed: onAddCustom,
              style: ElevatedButton.styleFrom(
                backgroundColor: green,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(
                    horizontal: 16, vertical: 14),
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(12)),
              ),
              child: Text(isTamil ? 'சேர்' : 'Add'),
            ),
          ]),
          const SizedBox(height: 8),
          Text(
            isTamil ? '* குறைந்தது ஒரு பயிர் தேவை' : '* At least one crop required',
            style: const TextStyle(fontSize: 11, color: Colors.black38),
          ),
        ],
      ),
    );
  }
}

// ── Step 4 — Livestock + Language ─────────────────────────────────────────────

class _Step4 extends StatelessWidget {
  final bool isTamil;
  final Set<String> selected;
  final List<String> customLivestock;
  final TextEditingController customCtrl;
  final ValueChanged<String> onToggle;
  final VoidCallback onAddCustom;
  final VoidCallback onCustomChanged;
  final String language;
  final ValueChanged<String> onLanguageChanged;

  const _Step4({
    required this.isTamil,
    required this.selected,
    required this.customLivestock,
    required this.customCtrl,
    required this.onToggle,
    required this.onAddCustom,
    required this.onCustomChanged,
    required this.language,
    required this.onLanguageChanged,
  });

  @override
  Widget build(BuildContext context) {
    final green = Theme.of(context).colorScheme.primary;
    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(20, 28, 20, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            isTamil ? 'கால்நடைகள் வளர்க்கிறீர்களா?' : 'Do you rear livestock?',
            style: const TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 4),
          Text(
            isTamil ? 'Optional — skip if not applicable'
                    : 'விரும்பினால் தவிர்க்கலாம்',
            style: const TextStyle(fontSize: 13, color: Colors.black38),
          ),
          const SizedBox(height: 20),
          // Predefined livestock
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: kLivestock.map((e) {
              final isSel = selected.contains(e.$1);
              return FilterChip(
                label: Text(e.$2, style: const TextStyle(fontSize: 13)),
                selected: isSel,
                onSelected: (_) => onToggle(e.$1),
                backgroundColor: Colors.white,
                selectedColor: const Color(0xFFD1F0D9),
                checkmarkColor: green,
                side: BorderSide(color: isSel ? green : Colors.black12),
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(20)),
              );
            }).toList(),
          ),
          // Custom livestock added
          if (customLivestock.isNotEmpty) ...[
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: customLivestock.map((c) {
                final k = 'custom:$c';
                final isSel = selected.contains(k);
                return FilterChip(
                  label: Text('✏️ $c', style: const TextStyle(fontSize: 13)),
                  selected: isSel,
                  onSelected: (_) => onToggle(k),
                  backgroundColor: Colors.amber.shade50,
                  selectedColor: const Color(0xFFD1F0D9),
                  checkmarkColor: green,
                  side: BorderSide(
                      color: isSel ? green : Colors.amber.shade200),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(20)),
                );
              }).toList(),
            ),
          ],
          const SizedBox(height: 20),
          // Add custom livestock
          Text(
            isTamil ? 'வேறு கால்நடை சேர்க்கவும்' : 'Add another livestock',
            style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
          ),
          const SizedBox(height: 8),
          Row(children: [
            Expanded(
              child: TextField(
                controller: customCtrl,
                onChanged: (_) => onCustomChanged(),
                onSubmitted: (_) => onAddCustom(),
                textCapitalization: TextCapitalization.words,
                decoration: InputDecoration(
                  hintText: isTamil ? 'கால்நடை பெயரை தட்டச்சு செய்யவும்' : 'Type livestock name',
                  filled: true,
                  fillColor: Colors.white,
                  contentPadding: const EdgeInsets.symmetric(
                      horizontal: 14, vertical: 10),
                  border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: BorderSide.none),
                  enabledBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: const BorderSide(color: Colors.black12)),
                ),
              ),
            ),
            const SizedBox(width: 8),
            ElevatedButton(
              onPressed: onAddCustom,
              style: ElevatedButton.styleFrom(
                backgroundColor: green,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(
                    horizontal: 16, vertical: 14),
                shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(12)),
              ),
              child: Text(isTamil ? 'சேர்' : 'Add'),
            ),
          ]),

          // ── Language ─────────────────────────────────────────────────────
          const SizedBox(height: 28),
          Text(
            isTamil ? 'மொழி / Language' : 'Language / மொழி',
            style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15),
          ),
          const SizedBox(height: 4),
          Text(
            isTamil ? 'வாணி உங்களுடன் இந்த மொழியில் பேசும்'
                    : 'Vaani will speak with you in this language',
            style: const TextStyle(fontSize: 12, color: Colors.black38),
          ),
          const SizedBox(height: 12),
          Row(children: [
            _LangBtn('ta', 'தமிழ்',   language, onLanguageChanged, green),
            const SizedBox(width: 12),
            _LangBtn('en', 'English', language, onLanguageChanged, green),
          ]),
        ],
      ),
    );
  }
}

class _LangBtn extends StatelessWidget {
  final String value, label, selected;
  final ValueChanged<String> onChanged;
  final Color green;
  const _LangBtn(this.value, this.label, this.selected, this.onChanged, this.green);

  @override
  Widget build(BuildContext context) {
    final active = selected == value;
    return Expanded(
      child: GestureDetector(
        onTap: () => onChanged(value),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 150),
          padding: const EdgeInsets.symmetric(vertical: 14),
          decoration: BoxDecoration(
            color: active ? green : Colors.white,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: active ? green : Colors.black12),
          ),
          child: Center(
            child: Text(label,
                style: TextStyle(
                    fontWeight: FontWeight.w600,
                    color: active ? Colors.white : Colors.black54)),
          ),
        ),
      ),
    );
  }
}
