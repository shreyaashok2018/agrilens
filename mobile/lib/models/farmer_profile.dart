import 'package:cloud_firestore/cloud_firestore.dart';

/// Stable profile for a registered farmer.
/// Stored in Firestore at farmers/{uid} and synced to voicebot /profile.
class FarmerProfile {
  final String uid;

  // Personal / location
  // name: Firestore + on-device only — see toApiJson(). Required at
  // onboarding (hasBasicInfo below) so the app can greet the farmer, but the
  // voicebot backend never receives it and never uses it to personalize a
  // reply (2026-08 — see CONTEXT.md bug #16).
  String? name;
  // village: removed entirely (2026-08) — collected nowhere, stored nowhere.
  // Taluk + district (fixed "Vellore" for this pilot) are coarse enough to
  // stay non-identifying while still giving useful advisory context.
  String? taluk;

  // Farm details
  double? farmSizeAcres;
  // Multiple selections allowed — many farms straddle soil types.
  // Keys from kSoilTypes: 'red' | 'black' | 'alluvial' | 'sandy_loam' | 'clay_loam'
  List<String> soilTypes;

  // What the farmer grows / rears
  List<String> primaryCrops;      // keys from kCrops, e.g. ['groundnut', 'rice']
  List<String> primaryLivestock;  // keys from kLivestock, e.g. ['goat', 'cattle']

  // Preferences
  String language; // 'ta' | 'en'

  bool profileComplete;
  DateTime? createdAt;

  FarmerProfile({
    required this.uid,
    this.name,
    this.taluk,
    this.farmSizeAcres,
    List<String>? soilTypes,
    List<String>? primaryCrops,
    List<String>? primaryLivestock,
    this.language = 'ta',
    this.profileComplete = false,
    this.createdAt,
  })  : soilTypes        = soilTypes        ?? [],
        primaryCrops     = primaryCrops     ?? [],
        primaryLivestock = primaryLivestock ?? [];

  factory FarmerProfile.empty(String uid) => FarmerProfile(uid: uid);

  /// Minimum required: name + at least one crop or livestock entry.
  bool get hasBasicInfo =>
      name != null &&
      name!.trim().isNotEmpty &&
      (primaryCrops.isNotEmpty || primaryLivestock.isNotEmpty);

  // ── Firestore serialization ───────────────────────────────────────────────

  /// Handles both shapes of soil_type: legacy single string ('red') from
  /// profiles saved before multi-select, and the current list form.
  static List<String> _soilList(dynamic raw) {
    if (raw == null) return [];
    if (raw is String) return raw.isEmpty ? [] : [raw];
    return List<String>.from(raw);
  }

  factory FarmerProfile.fromFirestore(String uid, Map<String, dynamic> data) {
    return FarmerProfile(
      uid:              uid,
      name:             data['name']             as String?,
      taluk:            data['taluk']             as String?,
      farmSizeAcres:    (data['farm_size_acres']  as num?)?.toDouble(),
      soilTypes:        _soilList(data['soil_type']),
      primaryCrops:     List<String>.from(data['primary_crops']     ?? []),
      primaryLivestock: List<String>.from(data['primary_livestock']  ?? []),
      language:         data['language']          as String? ?? 'ta',
      profileComplete:  data['profile_complete']  as bool?   ?? false,
      createdAt:        (data['created_at']      as Timestamp?)?.toDate(),
    );
  }

  Map<String, dynamic> toFirestore() {
    final map = <String, dynamic>{
      'name':              name,
      // Actively scrub any village value a profile saved before 2026-08
      // might still carry — this is a "delete", not merely "stop sending".
      'village':           FieldValue.delete(),
      'taluk':             taluk,
      'farm_size_acres':   farmSizeAcres,
      'soil_type':         soilTypes,
      'primary_crops':     primaryCrops,
      'primary_livestock': primaryLivestock,
      'language':          language,
      'profile_complete':  profileComplete,
      'updated_at':        FieldValue.serverTimestamp(),
    };
    if (createdAt == null) map['created_at'] = FieldValue.serverTimestamp();
    return map;
  }

  // ── Voicebot API serialization ────────────────────────────────────────────
  // name is deliberately NOT sent here (2026-08) — it stays in Firestore
  // only. The backend no longer personalizes replies with it, so there's
  // nothing for it to leak into stored transcripts/snippets. village was
  // dropped from the model entirely, so there's nothing to send for it either.

  Map<String, dynamic> toApiJson() => {
    'farmer_id':                          uid,
    if (taluk != null)                    'taluk':             taluk,
    if (farmSizeAcres != null)            'farm_size_acres':   farmSizeAcres,
    if (soilTypes.isNotEmpty)             'soil_type':         soilTypes,
    if (primaryCrops.isNotEmpty)          'crops_sown':        primaryCrops,
    if (primaryLivestock.isNotEmpty)      'livestock':         primaryLivestock,
    'language':                           language,
  };
}

// ── Reference data — Vellore district ────────────────────────────────────────

/// Top 15 crops grown in Vellore district + common additions.
/// Keys are internal identifiers; values are bilingual display labels.
const kCrops = [
  ('groundnut',      'நிலக்கடலை (Groundnut)'),
  ('rice',           'நெல் (Paddy / Rice)'),
  ('finger_millet',  'கேழ்வரகு (Finger Millet / Ragi)'),
  ('sorghum',        'சோளம் (Sorghum / Jowar)'),
  ('pearl_millet',   'கம்பு (Pearl Millet / Bajra)'),
  ('maize',          'மக்காச்சோளம் (Maize / Corn)'),
  ('sugarcane',      'கரும்பு (Sugarcane)'),
  ('cotton',         'பருத்தி (Cotton)'),
  ('tomato',         'தக்காளி (Tomato)'),
  ('brinjal',        'கத்திரிக்காய் (Brinjal / Eggplant)'),
  ('onion',          'வெங்காயம் (Onion)'),
  ('turmeric',       'மஞ்சள் (Turmeric)'),
  ('banana',         'வாழை (Banana)'),
  ('mango',          'மா (Mango)'),
  ('tamarind',       'புளி (Tamarind)'),
];

/// Livestock commonly reared in Vellore district.
const kLivestock = [
  ('cattle',          'மாடு / பசு (Cattle / Cow)'),
  ('buffalo',         'எருமை (Buffalo)'),
  ('goat',            'ஆடு (Goat)'),
  ('sheep',           'செம்மறி ஆடு (Sheep)'),
  ('country_chicken', 'நாட்டுக்கோழி (Country Chicken)'),
  ('duck',            'வாத்து (Duck)'),
  ('pig',             'பன்றி (Pig)'),
  ('ox',              'காளை / எருது (Ox / Bullock)'),
];

const kSoilTypes = [
  ('red',        'செம்மண் (Red Sandy Loam)'),
  ('black',      'கரிசல் மண் (Black Cotton)'),
  ('alluvial',   'வண்டல் மண் (Alluvial)'),
  ('sandy_loam', 'மணல் கலந்த மண் (Sandy Loam)'),
  ('clay_loam',  'களிமண் (Clay Loam)'),
];
