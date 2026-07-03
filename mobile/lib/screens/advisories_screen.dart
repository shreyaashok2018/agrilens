import 'package:flutter/material.dart';
import '../models/farmer_profile.dart';

/// Advisories & Predictions screen.
/// Shows agromet bulletins, seasonal calendar, and Vellore crop stats.
/// All content is bilingual, switching on profile.language.
class AdvisoriesScreen extends StatelessWidget {
  final FarmerProfile profile;
  const AdvisoriesScreen({super.key, required this.profile});

  bool get _ta => profile.language == 'ta';

  // Current season based on calendar month (Tamil Nadu cropping calendar).
  // Rabi wraps around the new year (Oct–Feb), so it needs an OR — the old
  // `m >= 10 && m <= 1` could never be true and Jan/Feb showed "Summer".
  _Season get _season {
    final m = DateTime.now().month;
    if (m >= 6 && m <= 9)  return _Season.kharif;   // SW Monsoon (Jun–Sep)
    if (m >= 10 || m <= 2) return _Season.rabi;     // NE Monsoon / Rabi (Oct–Feb)
    return _Season.summer;                          // Zaid / Summer (Mar–May)
  }

  @override
  Widget build(BuildContext context) {
    final green = Theme.of(context).colorScheme.primary;

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _seasonBanner(green),
          const SizedBox(height: 16),
          _agriAdvisory(green),
          const SizedBox(height: 16),
          _cropCalendar(green),
          const SizedBox(height: 16),
          _velloreStats(green),
          const SizedBox(height: 16),
          _livestockTips(green),
        ],
      ),
    );
  }

  // ── Season banner ──────────────────────────────────────────────────────────

  Widget _seasonBanner(Color green) {
    final s = _season;
    final seasonLabel = _ta ? s.labelTa : s.labelEn;
    final seasonDesc  = _ta ? s.descTa  : s.descEn;

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: [green, const Color(0xFF52B788)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: BorderRadius.circular(16),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            const Icon(Icons.wb_sunny_rounded, color: Colors.white70, size: 18),
            const SizedBox(width: 6),
            Text(
              _ta ? 'தற்போதைய பருவம்' : 'Current Season',
              style: const TextStyle(color: Colors.white70, fontSize: 12),
            ),
          ]),
          const SizedBox(height: 4),
          Text(seasonLabel,
              style: const TextStyle(
                  color: Colors.white,
                  fontSize: 20,
                  fontWeight: FontWeight.bold)),
          const SizedBox(height: 4),
          Text(seasonDesc,
              style: const TextStyle(color: Colors.white70, fontSize: 13)),
        ],
      ),
    );
  }

  // ── Agromet advisory ──────────────────────────────────────────────────────

  Widget _agriAdvisory(Color green) {
    final s = _season;
    return _Card(
      // Static seasonal guidance — labelled honestly so farmers don't mistake
      // it for today's live bulletin.
      title: _ta ? '🌱 பருவகால வழிகாட்டுதல்' : '🌱 Seasonal Guidance',
      subtitle: _ta ? 'பொது அறிவுரை — இன்றைய நேரடி அறிக்கை அல்ல'
                    : 'General guidance — not today\'s live bulletin',
      green: green,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ...((_ta ? s.advisoryBulletsTa : s.advisoryBulletsEn)
              .map((b) => _bullet(b, green))),
        ],
      ),
    );
  }

  // ── Crop calendar ─────────────────────────────────────────────────────────

  Widget _cropCalendar(Color green) {
    final rows = _ta ? _calendarRowsTa : _calendarRowsEn;
    return _Card(
      title: _ta ? '📅 பயிர் நாட்காட்டி — வேலூர்'
                 : '📅 Crop Calendar — Vellore',
      subtitle: _ta ? 'விதைப்பு மற்றும் அறுவடை காலம்'
                    : 'Sowing & harvesting periods',
      green: green,
      child: Table(
        columnWidths: const {
          0: FlexColumnWidth(2.2),
          1: FlexColumnWidth(1.8),
          2: FlexColumnWidth(1.8),
        },
        children: [
          TableRow(
            decoration: BoxDecoration(
              color: green.withOpacity(0.1),
              borderRadius: BorderRadius.circular(6),
            ),
            children: [
              _th(_ta ? 'பயிர்' : 'Crop'),
              _th(_ta ? 'விதைப்பு' : 'Sowing'),
              _th(_ta ? 'அறுவடை' : 'Harvest'),
            ],
          ),
          ...rows.map((r) => TableRow(children: [
            _td(r[0]),
            _td(r[1]),
            _td(r[2]),
          ])),
        ],
      ),
    );
  }

  // ── Vellore district stats ────────────────────────────────────────────────

  Widget _velloreStats(Color green) {
    final crops = _ta ? _statsCropsTa : _statsCropsEn;
    return _Card(
      title: _ta ? '🌾 வேலூர் மாவட்டம் — முக்கிய பயிர்கள்'
                 : '🌾 Vellore District — Key Crops',
      subtitle: _ta ? 'அதிகம் பயிரிடப்படும் பயிர்கள் (பரப்பளவு வரிசையில்)'
                    : 'Most cultivated crops (by area)',
      green: green,
      child: Column(
        children: crops.asMap().entries.map((e) {
          final rank = e.key + 1;
          final crop = e.value;
          return Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Row(children: [
              Container(
                width: 26, height: 26,
                decoration: BoxDecoration(
                  color: rank <= 3 ? green : Colors.grey.shade200,
                  shape: BoxShape.circle,
                ),
                child: Center(
                  child: Text('$rank',
                      style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.bold,
                          color: rank <= 3 ? Colors.white : Colors.black54)),
                ),
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(crop[0],
                        style: const TextStyle(
                            fontWeight: FontWeight.w600, fontSize: 13)),
                    Text(crop[1],
                        style: const TextStyle(
                            fontSize: 11, color: Colors.black45)),
                  ],
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                decoration: BoxDecoration(
                  color: const Color(0xFFD1F0D9),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(crop[2],
                    style: TextStyle(
                        fontSize: 11,
                        color: green,
                        fontWeight: FontWeight.w600)),
              ),
            ]),
          );
        }).toList(),
      ),
    );
  }

  // ── Livestock tips ────────────────────────────────────────────────────────

  Widget _livestockTips(Color green) {
    final tips = _ta ? _livestockTipsTa : _livestockTipsEn;
    return _Card(
      title: _ta ? '🐄 கால்நடை அறிவுரைகள்' : '🐄 Livestock Advisory',
      subtitle: _ta ? 'இந்த மாதத்திற்கான பராமரிப்பு குறிப்புகள்'
                    : 'This month\'s care tips',
      green: green,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: tips.map((t) => _bullet(t, green)).toList(),
      ),
    );
  }

  // ── Helpers ───────────────────────────────────────────────────────────────

  Widget _bullet(String text, Color green) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Container(
          margin: const EdgeInsets.only(top: 5),
          width: 6, height: 6,
          decoration: BoxDecoration(color: green, shape: BoxShape.circle),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Text(text, style: const TextStyle(fontSize: 14, height: 1.45)),
        ),
      ]),
    );
  }

  Widget _th(String t) => Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 7),
        child: Text(t,
            style: const TextStyle(
                fontSize: 13, fontWeight: FontWeight.bold, color: Colors.black87)),
      );

  Widget _td(String t) => Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
        child: Text(t, style: const TextStyle(fontSize: 13, color: Colors.black87)),
      );
}

// ── Card widget ───────────────────────────────────────────────────────────────

class _Card extends StatelessWidget {
  final String title, subtitle;
  final Color green;
  final Widget child;

  const _Card({
    required this.title,
    required this.subtitle,
    required this.green,
    required this.child,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(16),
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
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title,
              style: const TextStyle(
                  fontSize: 15, fontWeight: FontWeight.bold)),
          const SizedBox(height: 2),
          Text(subtitle,
              style: const TextStyle(fontSize: 11, color: Colors.black38)),
          const SizedBox(height: 14),
          child,
        ],
      ),
    );
  }
}

// ── Season enum ───────────────────────────────────────────────────────────────

enum _Season { kharif, rabi, summer }

extension _SeasonData on _Season {
  String get labelTa => switch (this) {
        _Season.kharif => 'கரிப் பருவம் (ஜூன் – செப்)',
        _Season.rabi   => 'ரபி பருவம் (அக்டோ – பிப்)',
        _Season.summer => 'கோடைக்கால பயிர் (மார் – மே)',
      };

  String get labelEn => switch (this) {
        _Season.kharif => 'Kharif Season (Jun – Sep)',
        _Season.rabi   => 'Rabi Season (Oct – Feb)',
        _Season.summer => 'Summer Crop (Mar – May)',
      };

  String get descTa => switch (this) {
        _Season.kharif => 'தென்மேற்கு பருவமழை காலம் — விதைப்பு தொடங்கும் நேரம்',
        _Season.rabi   => 'வடகிழக்கு பருவமழை காலம் — அறுவடை மற்றும் விதைப்பு',
        _Season.summer => 'கோடை நீர்ப்பாசன காலம் — குறைந்த மழை, நீர் சேமிக்கவும்',
      };

  String get descEn => switch (this) {
        _Season.kharif => 'SW Monsoon season — primary sowing time',
        _Season.rabi   => 'NE Monsoon season — harvest & rabi sowing',
        _Season.summer => 'Summer irrigated season — conserve water',
      };

  List<String> get advisoryBulletsTa => switch (this) {
        _Season.kharif => [
            'நிலக்கடலை மற்றும் நெல் விதைப்பை ஜூன் இறுதியில் தொடங்குங்கள்.',
            'விதை நேர்த்தி: Thiram 3 கி/கி விதையுடன் கலந்து பூசவும்.',
            'மண்ணை உழுது 2–3 வாரம் வெய்யிலில் காயவிடவும் (Solarization).',
            'அடியுரம் ஒரு ஏக்கருக்கு: N:P:K = 20:40:20 கி.கி. வரை.',
            'கரிப் பருவத்தில் போலி துருவிடை (false smut) கவனிக்கவும்.',
            'இன்றைய வானிலை அறிய வாணியிடம் கேளுங்கள் — "இந்த வாரம் மழை வருமா?"',
          ],
        _Season.rabi => [
            'அக்டோபர் இறுதி – நவம்பர் தொடக்கத்தில் நெல் நட்டு வைக்கவும்.',
            'வட கிழக்கு பருவமழையை நம்பி நீர்ப்பாசனம் குறைக்கவும்.',
            'கோதுமை மற்றும் பருப்பு வகைகளுக்கு இது ஏற்றகாலம்.',
            'அறுவடைக்கு பிறகு வயலை சமன்செய்து அடுத்த பயிருக்கு தயார்செய்யுங்கள்.',
          ],
        _Season.summer => [
            'நீர் சேமிப்பு முக்கியம் — சொட்டு நீர்ப்பாசனம் (Drip) பயன்படுத்தவும்.',
            'வெட்டவெளி பயிர்கள் (கோடை நெல், மக்காச்சோளம்) கவனமாக வளர்க்கவும்.',
            'கோடை வெப்பத்தில் பூச்சி தாக்குதல் அதிகரிக்கும் — கண்காணிக்கவும்.',
            'மண் ஈரப்பதம் காக்க Mulching பயன்படுத்தவும்.',
          ],
      };

  List<String> get advisoryBulletsEn => switch (this) {
        _Season.kharif => [
            'Begin groundnut & paddy sowing by end of June.',
            'Seed treatment: mix Thiram 3 g/kg seed before sowing.',
            'Plough and solar-dry the field for 2–3 weeks (solarization).',
            'Basal dose per acre: N:P:K = 20:40:20 kg.',
            'Watch for false smut and stem-borer in kharif paddy.',
            'For today\'s weather, ask Vaani — "Will it rain this week?"',
          ],
        _Season.rabi => [
            'Transplant paddy seedlings by late Oct – early Nov.',
            'Rely on NE monsoon; reduce supplementary irrigation.',
            'Good season for pulses and wheat varieties.',
            'Level the field after harvest to prepare for the next crop.',
          ],
        _Season.summer => [
            'Water conservation is critical — use drip irrigation.',
            'Summer rice and maize need careful water scheduling.',
            'Pest pressure rises in heat — monitor fields weekly.',
            'Apply mulch to retain soil moisture.',
          ],
      };
}

// ── Static data ───────────────────────────────────────────────────────────────

const _calendarRowsTa = [
  ['நிலக்கடலை',     'ஜூன் – ஜூலை',  'செப் – அக்'],
  ['நெல் (குறுவை)', 'ஜூன் – ஜூலை',  'செப் – நவ'],
  ['கேழ்வரகு',      'ஜூலை – ஆக',    'நவ – டிச'],
  ['சோளம்',         'ஜூன் / நவ',     '3–4 மாதம்'],
  ['கரும்பு',       'டிச – ஜன',      '10–12 மாதம்'],
  ['தக்காளி',       'அக் – நவ',      'ஜன – மார்'],
  ['வெங்காயம்',     'செப் – அக்',    'ஜன – பிப்'],
  ['மஞ்சள்',        'ஜூன் – ஜூலை',  '8–9 மாதம்'],
];

const _calendarRowsEn = [
  ['Groundnut',      'Jun – Jul',    'Sep – Oct'],
  ['Paddy (Kuruvai)','Jun – Jul',    'Sep – Nov'],
  ['Finger Millet',  'Jul – Aug',    'Nov – Dec'],
  ['Sorghum',        'Jun / Nov',    '3–4 months'],
  ['Sugarcane',      'Dec – Jan',    '10–12 months'],
  ['Tomato',         'Oct – Nov',    'Jan – Mar'],
  ['Onion',          'Sep – Oct',    'Jan – Feb'],
  ['Turmeric',       'Jun – Jul',    '8–9 months'],
];

const _statsCropsTa = [
  ['நிலக்கடலை', 'மிகவும் முக்கிய பணப்பயிர்', '~1.2 லட்சம் ஹெக்.'],
  ['நெல்',       'முக்கிய உணவு பயிர்',          '~60,000 ஹெக்.'],
  ['கரும்பு',   'வேலூர் மற்றும் திருப்பத்தூர்', '~15,000 ஹெக்.'],
  ['கேழ்வரகு',  'சிறு தானிய பயிர்',              '~12,000 ஹெக்.'],
  ['சோளம்',      'தீவன மற்றும் உணவு',            '~10,000 ஹெக்.'],
];

const _statsCropsEn = [
  ['Groundnut',     'Primary cash crop of Vellore',    '~1.2 L ha'],
  ['Paddy',         'Main food grain crop',             '~60,000 ha'],
  ['Sugarcane',     'Vellore & Tirupattur districts',   '~15,000 ha'],
  ['Finger Millet', 'Minor millet, drought-tolerant',   '~12,000 ha'],
  ['Sorghum',       'Fodder & food grain',               '~10,000 ha'],
];

const _livestockTipsTa = [
  'கரிப் காலத்தில் கால்நடைகளுக்கு ஒட்டுண்ணி (tick) தாக்குதல் அதிகம் — Acaricide தெளிக்கவும்.',
  'பால் உற்பத்தி அதிகரிக்க தடுப்பூசி கால அட்டவணையை பின்பற்றவும்.',
  'ஆடுகளுக்கு PPR மற்றும் Enterotoxaemia தடுப்பூசி போடவும்.',
  'மழைக்காலத்தில் Foot-and-Mouth Disease (FMD) பரவும் — தகுந்த சுகாதாரம் கடைப்பிடிக்கவும்.',
  'கோழி வளர்ப்பில் Marek\'s Disease தடுப்பூசி குஞ்சுகளுக்கு முதல் நாளே போடவும்.',
];

const _livestockTipsEn = [
  'Kharif rains increase tick load on cattle — spray Acaricide monthly.',
  'Follow vaccination schedule to maintain milk production.',
  'Vaccinate goats against PPR and Enterotoxaemia before monsoon.',
  'FMD spreads in wet season — maintain hygiene in livestock sheds.',
  'Vaccinate day-old chicks against Marek\'s Disease immediately.',
];
