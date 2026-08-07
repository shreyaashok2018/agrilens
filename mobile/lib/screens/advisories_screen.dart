import 'package:flutter/material.dart';

import '../models/farmer_profile.dart';
import '../services/api_service.dart';
import '../services/app_events.dart';

/// Advisories tab — live data only, no hardcoded advice.
///
/// Everything shown here comes from the voicebot's GET /advisories bundle:
///   • weather         — Open-Meteo current conditions + 5-day forecast
///   • weather_warning — official IMD 5-day warning, rainfall vs normal, and
///                       nowcast for Vellore (null if the fetcher VM's
///                       snapshot is unavailable — see CONTEXT.md)
///   • bulletin        — latest parsed govt agromet bulletin for Vellore
///   • contacts        — verified helpline numbers (KVK Vellore, TNAU)
/// The only client-side content is the season banner, which is computed
/// from the calendar date.
class AdvisoriesScreen extends StatefulWidget {
  final FarmerProfile profile;
  const AdvisoriesScreen({super.key, required this.profile});

  @override
  State<AdvisoriesScreen> createState() => _AdvisoriesScreenState();
}

class _AdvisoriesScreenState extends State<AdvisoriesScreen> {
  late Future<Map<String, dynamic>> _future;

  bool get _ta => widget.profile.language == 'ta';

  Future<Map<String, dynamic>> _load() =>
      ApiService().fetchAdvisories(crops: widget.profile.primaryCrops);

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  Future<void> _refresh() async {
    AppEvents.log('advisories_refresh');
    setState(() => _future = _load());
    await _future;
  }

  // Current season from the Tamil Nadu cropping calendar. Rabi wraps the
  // new year (Oct–Feb), hence the OR.
  _Season get _season {
    final m = DateTime.now().month;
    if (m >= 6 && m <= 9) return _Season.kharif;
    if (m >= 10 || m <= 2) return _Season.rabi;
    return _Season.summer;
  }

  @override
  Widget build(BuildContext context) {
    final green = Theme.of(context).colorScheme.primary;

    return RefreshIndicator(
      onRefresh: _refresh,
      child: FutureBuilder<Map<String, dynamic>>(
        future: _future,
        builder: (ctx, snap) {
          final children = <Widget>[
            _seasonBanner(green),
            const SizedBox(height: 16),
          ];

          if (snap.connectionState == ConnectionState.waiting) {
            children.add(const Padding(
              padding: EdgeInsets.symmetric(vertical: 48),
              child: Center(child: CircularProgressIndicator(strokeWidth: 2)),
            ));
          } else if (snap.hasError) {
            children.add(_errorCard(green));
          } else {
            final data = snap.data ?? {};
            final weather = (data['weather'] as Map<String, dynamic>?) ?? {};
            final weatherWarning = data['weather_warning'] as Map<String, dynamic>?;
            final prices = (data['market_prices'] as List?) ?? [];
            final bulletin = (data['bulletin'] as Map<String, dynamic>?) ?? {};
            final contacts = (data['contacts'] as Map<String, dynamic>?) ?? {};

            children.addAll([
              // Safety-relevant — shown first, above even live weather.
              _warningCard(weatherWarning, green),
              const SizedBox(height: 16),
              _weatherCard(weather, green),
              const SizedBox(height: 16),
              if (prices.isNotEmpty) ...[
                _marketCard(prices, green),
                const SizedBox(height: 16),
              ],
              _bulletinCard(bulletin, green),
              const SizedBox(height: 16),
              _contactsCard(contacts, green),
            ]);
          }

          return SingleChildScrollView(
            physics: const AlwaysScrollableScrollPhysics(),
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: children,
            ),
          );
        },
      ),
    );
  }

  // ── Season banner (computed from date) ─────────────────────────────────────

  Widget _seasonBanner(Color green) {
    final s = _season;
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
          Text(_ta ? s.labelTa : s.labelEn,
              style: const TextStyle(
                  color: Colors.white, fontSize: 20, fontWeight: FontWeight.bold)),
          const SizedBox(height: 4),
          Text(_ta ? s.descTa : s.descEn,
              style: const TextStyle(color: Colors.white70, fontSize: 13)),
        ],
      ),
    );
  }

  // ── Live weather ────────────────────────────────────────────────────────────

  Widget _weatherCard(Map<String, dynamic> weather, Color green) {
    final source = weather['source'] as String? ?? '';
    final live = source.startsWith('Open-Meteo');

    if (!live) {
      return _Card(
        title: _ta ? '🌦️ வானிலை' : '🌦️ Weather',
        subtitle: _ta ? 'நேரடி வானிலை தற்போது கிடைக்கவில்லை'
                      : 'Live weather currently unavailable',
        green: green,
        child: Text(
          _ta
              ? 'சிறிது நேரம் கழித்து கீழே இழுத்து புதுப்பிக்கவும்.'
              : 'Pull down to refresh in a little while.',
          style: const TextStyle(fontSize: 14, color: Colors.black54),
        ),
      );
    }

    final current = (weather['current'] as Map<String, dynamic>?) ?? {};
    final forecast = (weather['5_day_forecast'] as List?) ?? [];
    final notes = (weather['farming_notes'] as List?) ?? [];

    return _Card(
      title: _ta ? '🌦️ இன்றைய வானிலை — வேலூர்' : '🌦️ Live Weather — Vellore',
      subtitle: 'Open-Meteo',
      green: green,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            _weatherStat(Icons.thermostat_rounded,
                '${current['temperature_c'] ?? '–'}°C', green),
            _weatherStat(Icons.water_drop_outlined,
                '${current['humidity_pct'] ?? '–'}%', green),
            _weatherStat(Icons.air_rounded,
                '${current['wind_kmh'] ?? '–'} km/h', green),
          ]),
          const SizedBox(height: 4),
          Text(
            _conditionLabel(current['condition'] as String?),
            style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
          ),
          if (forecast.isNotEmpty) ...[
            const SizedBox(height: 12),
            const Divider(height: 1),
            const SizedBox(height: 8),
            ...forecast.take(5).map((d) => _forecastRow(d as Map<String, dynamic>)),
          ],
          if (notes.isNotEmpty) ...[
            const SizedBox(height: 10),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: const Color(0xFFFFF8E1),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _ta ? 'விவசாயத்திற்கு பொருள்' : 'What this means for farming',
                    style: const TextStyle(
                        fontSize: 12.5, fontWeight: FontWeight.bold,
                        color: Color(0xFF7A5C00)),
                  ),
                  const SizedBox(height: 4),
                  ...notes.map((n) => Padding(
                        padding: const EdgeInsets.only(bottom: 4),
                        child: Text('• $n',
                            style: const TextStyle(
                                fontSize: 13, height: 1.4,
                                color: Color(0xFF5D4A00))),
                      )),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _weatherStat(IconData icon, String value, Color green) {
    return Expanded(
      child: Row(children: [
        Icon(icon, size: 18, color: green),
        const SizedBox(width: 4),
        Text(value,
            style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
      ]),
    );
  }

  Widget _forecastRow(Map<String, dynamic> d) {
    final rain = (d['rainfall_mm'] as num?) ?? 0;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(children: [
        SizedBox(
          width: 88,
          child: Text(_shortDate(d['date'] as String?),
              style: const TextStyle(fontSize: 13, color: Colors.black54)),
        ),
        Expanded(
          child: Text(_conditionLabel(d['condition'] as String?),
              style: const TextStyle(fontSize: 13)),
        ),
        Text('${d['temp_min_c'] ?? '–'}–${d['temp_max_c'] ?? '–'}°',
            style: const TextStyle(fontSize: 13)),
        const SizedBox(width: 10),
        SizedBox(
          width: 62,
          child: Text(
            rain > 0 ? '💧 ${rain.toStringAsFixed(0)}mm' : '—',
            textAlign: TextAlign.right,
            style: TextStyle(
                fontSize: 13,
                color: rain > 20 ? Colors.blue.shade700 : Colors.black45),
          ),
        ),
      ]),
    );
  }

  /// Weather conditions arrive as English WMO descriptions from the backend.
  /// Map the common ones to Tamil; fall back to the English string.
  String _conditionLabel(String? condition) {
    if (condition == null) return '–';
    if (!_ta) return condition;
    const ta = {
      'Clear sky': 'தெளிவான வானம்',
      'Mainly clear': 'பெரும்பாலும் தெளிவு',
      'Partly cloudy': 'ஓரளவு மேகமூட்டம்',
      'Overcast': 'முழு மேகமூட்டம்',
      'Foggy': 'மூடுபனி',
      'Light drizzle': 'லேசான தூறல்',
      'Moderate drizzle': 'மிதமான தூறல்',
      'Dense drizzle': 'அடர் தூறல்',
      'Slight rain': 'லேசான மழை',
      'Moderate rain': 'மிதமான மழை',
      'Heavy rain': 'கன மழை',
      'Slight rain showers': 'லேசான மழைப்பொழிவு',
      'Moderate rain showers': 'மிதமான மழைப்பொழிவு',
      'Heavy rain showers': 'கனமழைப் பொழிவு',
      'Thunderstorm': 'இடியுடன் மழை',
      'Thunderstorm with hail': 'ஆலங்கட்டி இடி மழை',
      'Heavy thunderstorm with hail': 'கடும் ஆலங்கட்டி இடி மழை',
    };
    return ta[condition] ?? condition;
  }

  String _shortDate(String? iso) {
    if (iso == null) return '–';
    final dt = DateTime.tryParse(iso);
    if (dt == null) return iso;
    const daysTa = ['திங்', 'செவ்', 'புத', 'வியா', 'வெள்', 'சனி', 'ஞாயி'];
    const daysEn = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    final day = (_ta ? daysTa : daysEn)[dt.weekday - 1];
    return '$day ${dt.day}/${dt.month}';
  }

  // ── Official IMD weather warning ────────────────────────────────────────────
  // Source: weather_warning in the /advisories bundle — see
  // data_sources.py::get_weather_warning(). null when the fetcher VM's
  // snapshot is unavailable/stale; a present-but-empty result (no active
  // hazards) still renders as a reassuring "all clear" card, since that's
  // itself useful information on this tab (unlike the chat prompt, which
  // stays silent to avoid "no warning" noise on every turn).

  static const Map<String, String> _hazardTa = {
    'No Warning': 'எச்சரிக்கை இல்லை',
    'Heavy Rain': 'கன மழை',
    'Heavy Snow': 'கன பனிப்பொழிவு',
    'Thunderstorm & Lightning, Squall': 'இடி மின்னலுடன் புயல்',
    'Hailstorm': 'ஆலங்கட்டி மழை',
    'Dust Storm': 'புழுதிப் புயல்',
    'Dust Raising Winds': 'புழுதி எழுப்பும் காற்று',
    'Strong Surface Winds': 'கடுமையான காற்று',
    'Heat Wave': 'வெப்ப அலை',
    'Hot Day': 'வெப்பமான நாள்',
    'Warm Night': 'சூடான இரவு',
    'Cold Wave': 'குளிர் அலை',
    'Cold Day': 'குளிர்ந்த நாள்',
    'Ground Frost': 'தரை உறைபனி',
    'Fog': 'மூடுபனி',
    'Very Heavy Rain': 'கடுமையான கன மழை',
    'Extremely Heavy Rain': 'மிக கடுமையான கன மழை',
  };

  static const Map<String, String> _rainCategoryTa = {
    'Large Excess': 'அதிக மிகை', 'Excess': 'மிகை', 'Normal': 'சாதாரணம்',
    'Deficient': 'பற்றாக்குறை', 'Large Deficient': 'அதிக பற்றாக்குறை',
    'No Rain': 'மழை இல்லை', 'No Data': 'தகவல் இல்லை',
  };

  static const Map<String, String> _severityTa = {
    'Red': 'சிவப்பு', 'Orange': 'ஆரஞ்சு', 'Yellow': 'மஞ்சள்', 'Green': 'பச்சை',
    'Unknown': '—',
  };

  static const Map<String, Color> _severityColor = {
    'Red':    Color(0xFFD32F2F),
    'Orange': Color(0xFFF57C00),
    'Yellow': Color(0xFFF9A825),
    'Green':  Color(0xFF2E7D32),
    'Unknown': Colors.black38,
  };

  String _hazardLabel(String en) => _ta ? (_hazardTa[en] ?? en) : en;
  String _rainCategoryLabel(String en) => _ta ? (_rainCategoryTa[en] ?? en) : en;
  String _severityLabel(String en) => _ta ? (_severityTa[en] ?? en) : en;

  Widget _warningCard(Map<String, dynamic>? warningData, Color green) {
    if (warningData == null) {
      // Snapshot unavailable/stale — say so plainly rather than pretending
      // there's no risk (silently omitting the card could read as "all clear").
      return _Card(
        title: _ta ? '⚠️ வானிலை எச்சரிக்கை' : '⚠️ Weather Warning',
        subtitle: 'IMD',
        green: green,
        child: Text(
          _ta ? 'அதிகாரப்பூர்வ எச்சரிக்கை தரவு தற்போது கிடைக்கவில்லை.'
              : 'Official warning data is temporarily unavailable.',
          style: const TextStyle(fontSize: 13, color: Colors.black54),
        ),
      );
    }

    final warning  = (warningData['warning'] as Map<String, dynamic>?) ?? {};
    final rainfall = (warningData['rainfall'] as Map<String, dynamic>?) ?? {};
    final nowcast  = (warningData['nowcast'] as Map<String, dynamic>?) ?? {};
    final days     = (warning['days'] as List?) ?? [];

    final hasActiveWarning = days.any((d) => ((d['hazards'] as List?) ?? []).isNotEmpty);
    final nowcastActive    = ((nowcast['active_conditions'] as List?) ?? []).isNotEmpty;
    final dailyCat  = (rainfall['daily'] as Map?)?['category'] as String? ?? '';
    final seasonCat = (rainfall['season_to_date'] as Map?)?['category'] as String? ?? '';
    final rainNotable = !['', 'Normal', 'No Data'].contains(dailyCat) ||
                        !['', 'Normal', 'No Data'].contains(seasonCat);

    if (!hasActiveWarning && !nowcastActive && !rainNotable) {
      return _Card(
        title: _ta ? '✅ வானிலை எச்சரிக்கை இல்லை' : '✅ No Active Weather Warning',
        subtitle: 'IMD',
        green: green,
        child: Text(
          _ta ? 'அடுத்த 5 நாட்களுக்கு அதிகாரப்பூர்வ எச்சரிக்கை எதுவும் இல்லை.'
              : 'No official warnings for the next 5 days.',
          style: const TextStyle(fontSize: 13, color: Colors.black54),
        ),
      );
    }

    return _Card(
      title: _ta ? '⚠️ வானிலை எச்சரிக்கை' : '⚠️ Weather Warning',
      subtitle: 'IMD (India Meteorological Department)',
      green: green,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (nowcastActive) ...[
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(10),
              margin: const EdgeInsets.only(bottom: 10),
              decoration: BoxDecoration(
                color: (_severityColor[nowcast['severity']] ?? Colors.black38)
                    .withOpacity(0.12),
                borderRadius: BorderRadius.circular(10),
                border: Border.all(
                    color: _severityColor[nowcast['severity']] ?? Colors.black38),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _ta ? 'அடுத்த சில மணி நேரங்களில்' : 'Next few hours',
                    style: const TextStyle(fontSize: 11.5, color: Colors.black54),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    ((nowcast['active_conditions'] as List?) ?? [])
                        .map((c) => _hazardLabel(c as String))
                        .join(', '),
                    style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600),
                  ),
                ],
              ),
            ),
          ],
          if (hasActiveWarning) ...[
            Row(
              children: days.map((d) {
                final sev = (d as Map<String, dynamic>)['severity'] as String? ?? 'Unknown';
                return Expanded(
                  child: Container(
                    margin: const EdgeInsets.only(right: 4),
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    decoration: BoxDecoration(
                      color: _severityColor[sev],
                      borderRadius: BorderRadius.circular(6),
                    ),
                    child: Text(
                      'D${(d['day_offset'] as int) + 1}',
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                          fontSize: 11, color: Colors.white, fontWeight: FontWeight.bold),
                    ),
                  ),
                );
              }).toList(),
            ),
            const SizedBox(height: 8),
            ...days.where((d) => ((d as Map)['hazards'] as List).isNotEmpty).map((d) {
              final m = d as Map<String, dynamic>;
              final hazards = (m['hazards'] as List)
                  .map((h) => _hazardLabel(h as String))
                  .join(', ');
              return Padding(
                padding: const EdgeInsets.only(bottom: 3),
                child: Text(
                  '${_ta ? "நாள்" : "Day"} ${(m['day_offset'] as int) + 1} '
                  '(${_severityLabel(m['severity'] as String)}): $hazards',
                  style: const TextStyle(fontSize: 13),
                ),
              );
            }),
          ],
          if (rainNotable) ...[
            SizedBox(height: hasActiveWarning || nowcastActive ? 10 : 0),
            const Divider(height: 1),
            const SizedBox(height: 8),
            Text(
              _ta ? 'மழை (சாதாரணத்துடன் ஒப்பிடும்போது)'
                  : 'Rainfall vs normal',
              style: const TextStyle(fontSize: 12, color: Colors.black54),
            ),
            const SizedBox(height: 2),
            Text(
              '${_ta ? "இன்று" : "Today"}: ${_rainCategoryLabel(dailyCat)}'
              '${seasonCat.isNotEmpty ? "  |  ${_ta ? "பருவம்" : "Season"}: "
                  "${_rainCategoryLabel(seasonCat)}" : ""}',
              style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
            ),
          ],
        ],
      ),
    );
  }

  // ── Market prices (farmer's crops, official Agmarknet) ─────────────────────

  Widget _marketCard(List prices, Color green) {
    return _Card(
      title: _ta ? '💰 இன்றைய சந்தை விலை' : '💰 Today\'s Market Prices',
      subtitle: _ta ? 'Agmarknet — வேளாண் அமைச்சகம், அரசு தரவு'
                    : 'Agmarknet — Ministry of Agriculture (official)',
      green: green,
      child: Column(
        children: prices.cast<Map<String, dynamic>>().map((entry) {
          final top = (entry['top'] as Map<String, dynamic>?) ?? {};
          final modal = num.tryParse('${top['price_modal']}');
          final perKg = modal != null ? (modal / 100).toStringAsFixed(0) : null;
          final isFallback =
              (entry['scope'] as String? ?? '').contains('Tamil Nadu');

          return Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('${top['commodity'] ?? entry['crop']}',
                          style: const TextStyle(
                              fontSize: 14, fontWeight: FontWeight.w600)),
                      Text(
                        '${top['market'] ?? ''} · ${top['date'] ?? ''}'
                        '${isFallback ? (_ta ? ' · வேலூருக்கு வெளியே' : ' · outside Vellore') : ''}',
                        style: const TextStyle(
                            fontSize: 11.5, color: Colors.black45),
                      ),
                    ],
                  ),
                ),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      modal != null ? '₹$modal' : '—',
                      style: TextStyle(
                          fontSize: 16,
                          fontWeight: FontWeight.bold,
                          color: green),
                    ),
                    Text(
                      perKg != null
                          ? (_ta ? '/குவிண்டால் (≈₹$perKg/கிலோ)'
                                 : '/quintal (≈₹$perKg/kg)')
                          : '',
                      style: const TextStyle(
                          fontSize: 10.5, color: Colors.black45),
                    ),
                  ],
                ),
              ],
            ),
          );
        }).toList(),
      ),
    );
  }

  // ── Bulletin advisories ─────────────────────────────────────────────────────

  Widget _bulletinCard(Map<String, dynamic> bulletin, Color green) {
    final cropRows = (bulletin['crop_advisories'] as List?) ?? [];
    final animalRows = (bulletin['livestock_advisories'] as List?) ?? [];
    final date = bulletin['bulletin_date'] as String?;
    final period = bulletin['forecast_period'] as String?;

    if (cropRows.isEmpty && animalRows.isEmpty) {
      return _Card(
        title: _ta ? '📋 அரசு வேளாண் அறிக்கை' : '📋 Govt Agromet Bulletin',
        subtitle: _ta ? 'இன்றைய அறிக்கை இன்னும் வரவில்லை'
                      : 'No bulletin available yet',
        green: green,
        child: Text(
          _ta
              ? 'புதிய அறிக்கை வந்ததும் இங்கே காண்பிக்கப்படும். வாணியிடம் நேரடியாகவும் கேட்கலாம்.'
              : 'The next bulletin will appear here. You can also ask Vaani directly.',
          style: const TextStyle(fontSize: 14, color: Colors.black54),
        ),
      );
    }

    // Farmer's own crops first, then everything else.
    final myCropKeys =
        widget.profile.primaryCrops.map((k) => k.toLowerCase()).toSet();
    bool isMine(Map<String, dynamic> r) {
      final crop = (r['crop'] as String? ?? '').toLowerCase();
      return myCropKeys.any((k) => crop.contains(k) || k.contains(crop));
    }

    final rows = [...cropRows.cast<Map<String, dynamic>>()];
    rows.sort((a, b) => (isMine(b) ? 1 : 0) - (isMine(a) ? 1 : 0));

    return _Card(
      title: _ta ? '📋 அரசு வேளாண் அறிக்கை — வேலூர்'
                 : '📋 Govt Agromet Bulletin — Vellore',
      subtitle: [
        if (date != null) (_ta ? 'தேதி: $date' : 'Issued: $date'),
        if (period != null) period,
      ].join(' · '),
      green: green,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ...rows.map((r) => _advisoryRow(row: r, kind: 'crop',
              highlight: isMine(r), green: green)),
          if (animalRows.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(
              _ta ? 'கால்நடைகள்' : 'Livestock',
              style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 4),
            ...animalRows.cast<Map<String, dynamic>>().map((r) =>
                _advisoryRow(row: r, kind: 'animal',
                    highlight: false, green: green)),
          ],
        ],
      ),
    );
  }

  /// Category tag shown on each advisory row, translated for the Tamil UI.
  String _categoryLabel(String? cat) {
    if (cat == null || cat.isEmpty) return '';
    if (!_ta) return cat;
    const ta = {
      'disease': 'நோய்', 'pest': 'பூச்சி', 'irrigation': 'நீர்ப்பாசனம்',
      'fertilizer': 'உரம்', 'nutrition': 'ஊட்டச்சத்து', 'harvest': 'அறுவடை',
      'weather': 'வானிலை', 'sowing': 'விதைப்பு', 'general': 'பொது',
    };
    return ta[cat] ?? cat;
  }

  String _rowTitle(String? en, String? ta) {
    if (_ta && ta != null && ta.isNotEmpty) {
      return en != null && en.isNotEmpty ? '$ta ($en)' : ta;
    }
    if (en != null && en.isNotEmpty) {
      return ta != null && ta.isNotEmpty ? '$en ($ta)' : en;
    }
    return ta ?? '–';
  }

  /// One bulletin advisory. Rows carry action/action_ta + reason/reason_ta
  /// (there is no single "advisory" field), plus category and priority.
  Widget _advisoryRow({
    required Map<String, dynamic> row,
    required String kind, // 'crop' | 'animal'
    required bool highlight,
    required Color green,
  }) {
    final title = _rowTitle(row[kind] as String?, row['${kind}_ta'] as String?);
    final action = _ta
        ? (row['action_ta'] as String? ?? row['action'] as String? ?? '')
        : (row['action'] as String? ?? row['action_ta'] as String? ?? '');
    final reason = _ta
        ? (row['reason_ta'] as String? ?? '')
        : (row['reason'] as String? ?? '');
    final category = _categoryLabel(row['category'] as String?);
    final isHigh = row['priority'] == 'high';

    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: highlight ? const Color(0xFFEAF7EE) : const Color(0xFFF8F8F5),
        borderRadius: BorderRadius.circular(10),
        border: highlight ? Border.all(color: green.withOpacity(0.4)) : null,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(children: [
            if (isHigh)
              const Padding(
                padding: EdgeInsets.only(right: 5),
                child: Icon(Icons.priority_high_rounded,
                    size: 14, color: Colors.red),
              ),
            Expanded(
              child: Text(title,
                  style: const TextStyle(
                      fontSize: 13.5, fontWeight: FontWeight.bold)),
            ),
            if (category.isNotEmpty)
              Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                decoration: BoxDecoration(
                  color: green.withOpacity(0.12),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(category,
                    style: TextStyle(fontSize: 10.5, color: green)),
              ),
            if (highlight)
              Padding(
                padding: const EdgeInsets.only(left: 6),
                child: Text(_ta ? 'உங்கள் பயிர்' : 'Your crop',
                    style: TextStyle(fontSize: 11, color: green)),
              ),
          ]),
          if (action.isNotEmpty) ...[
            const SizedBox(height: 5),
            Text(action, style: const TextStyle(fontSize: 13.5, height: 1.45)),
          ],
          if (reason.isNotEmpty) ...[
            const SizedBox(height: 3),
            Text(
              (_ta ? 'காரணம்: ' : 'Why: ') + reason,
              style: const TextStyle(
                  fontSize: 12, color: Colors.black54, height: 1.4),
            ),
          ],
        ],
      ),
    );
  }

  // ── Contacts ────────────────────────────────────────────────────────────────

  Widget _contactsCard(Map<String, dynamic> contacts, Color green) {
    final kvk = contacts['kvk_contact'] as String?;
    final tnau = contacts['tnau_helpline'] as String?;

    return _Card(
      title: _ta ? '📞 உதவி எண்கள்' : '📞 Helplines',
      subtitle: _ta ? 'சரிபார்க்கப்பட்ட அரசு தொடர்புகள்'
                    : 'Verified government contacts',
      green: green,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (kvk != null) _contactRow(Icons.agriculture_rounded, kvk),
          if (tnau != null)
            _contactRow(Icons.support_agent_rounded,
                _ta ? 'TNAU உதவி எண்: $tnau' : 'TNAU helpline: $tnau'),
          _contactRow(Icons.phone_in_talk_rounded,
              _ta ? 'கிசான் கால் சென்டர்: 1800-180-1551'
                  : 'Kisan Call Centre: 1800-180-1551'),
        ],
      ),
    );
  }

  Widget _contactRow(IconData icon, String text) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: Row(children: [
        Icon(icon, size: 18, color: Colors.black45),
        const SizedBox(width: 8),
        Expanded(child: Text(text, style: const TextStyle(fontSize: 13.5))),
      ]),
    );
  }

  // ── Error state ─────────────────────────────────────────────────────────────

  Widget _errorCard(Color green) {
    return _Card(
      title: _ta ? '⚠️ தரவு கிடைக்கவில்லை' : '⚠️ Could not load data',
      subtitle: _ta ? 'இணைய இணைப்பை சரிபார்க்கவும்'
                    : 'Please check your connection',
      green: green,
      child: Align(
        alignment: Alignment.centerLeft,
        child: TextButton.icon(
          onPressed: () => setState(() {
            _future = ApiService().fetchAdvisories();
          }),
          icon: Icon(Icons.refresh_rounded, size: 18, color: green),
          label: Text(_ta ? 'மீண்டும் முயற்சி' : 'Try again',
              style: TextStyle(color: green)),
        ),
      ),
    );
  }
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
      width: double.infinity,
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
              style: const TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
          const SizedBox(height: 2),
          Text(subtitle,
              style: const TextStyle(fontSize: 11.5, color: Colors.black38)),
          const SizedBox(height: 12),
          child,
        ],
      ),
    );
  }
}

// ── Season (computed from calendar date — the only client-side content) ──────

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
}
