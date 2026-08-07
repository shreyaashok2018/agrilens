import 'dart:typed_data';
import 'package:firebase_auth/firebase_auth.dart';
import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';
import 'dart:convert';

import '../models/farmer_profile.dart';

const String _voicebotUrl = 'https://agrilens-voicebot-1080156568368.asia-south1.run.app';

Future<String?> _getIdToken() async =>
    await FirebaseAuth.instance.currentUser?.getIdToken();

String get _currentUid => FirebaseAuth.instance.currentUser?.uid ?? '';

class ApiService {
  String? _sessionId;

  Map<String, String> get _baseHeaders => {'Accept': 'application/json'};

  Future<Map<String, String>> _authHeaders() async {
    final token = await _getIdToken();
    return {
      ..._baseHeaders,
      if (token != null) 'Authorization': 'Bearer $token',
      if (_sessionId != null) 'X-Session-ID': _sessionId!,
    };
  }

  // ── Voice ──────────────────────────────────────────────────────────────────

  /// Send audio bytes → JSON {transcript, response, session_id, stt_error}.
  /// Pass [language] so the backend can return error messages in the right language.
  Future<VoiceResponse> sendVoice(Uint8List audioBytes, String mimeType,
      {String language = 'ta'}) async {
    final uri     = Uri.parse('$_voicebotUrl/voice');
    final request = http.MultipartRequest('POST', uri);

    final headers = await _authHeaders();
    request.headers.addAll(headers);

    request.fields['farmer_id']  = _currentUid;
    request.fields['session_id'] = _sessionId ?? '';
    request.fields['language']   = language;

    request.files.add(http.MultipartFile.fromBytes(
      'audio',
      audioBytes,
      filename:    'recording.${mimeType.contains('webm') ? 'webm' : mimeType.contains('m4a') ? 'm4a' : 'wav'}',
      contentType: MediaType.parse(mimeType),
    ));

    final streamed = await request.send();
    final response = await http.Response.fromStream(streamed);

    if (response.statusCode != 200) {
      throw Exception('Voice API ${response.statusCode}: ${response.body}');
    }

    final body = jsonDecode(response.body) as Map<String, dynamic>;
    _rememberSession(body, response.headers);
    return VoiceResponse.fromJson(body);
  }

  /// Keep the server-issued session id so follow-up questions share context.
  /// Without this every request starts a brand-new conversation and Vaani
  /// forgets everything between turns.
  void _rememberSession(Map<String, dynamic> body, Map<String, String> headers) {
    final id = (body['session_id'] as String?) ?? headers['x-session-id'];
    if (id != null && id.isNotEmpty) _sessionId = id;
  }

  // ── Text ───────────────────────────────────────────────────────────────────

  Future<VoiceResponse> sendText(String text, {String language = 'ta'}) async {
    final uri     = Uri.parse('$_voicebotUrl/text');
    final headers = await _authHeaders();

    final response = await http.post(
      uri,
      headers: {...headers, 'Content-Type': 'application/json'},
      body: jsonEncode({
        'query':      text,
        'farmer_id':  _currentUid,
        'session_id': _sessionId ?? '',
        'language':   language,
      }),
    );

    if (response.statusCode != 200) {
      throw Exception('Text API ${response.statusCode}: ${response.body}');
    }

    final body = jsonDecode(response.body) as Map<String, dynamic>;
    _rememberSession(body, response.headers);
    return VoiceResponse.fromJson(body);
  }

  // ── TTS ────────────────────────────────────────────────────────────────────

  /// TTS audio + mime type. If the requested language didn't match the
  /// text's language (toggle changed since the message was written), the
  /// backend translates before speaking and returns the spoken text in the
  /// X-Spoken-Text header (base64) so the bubble can update to match.
  Future<TtsAudio> fetchTts(String text, {String language = 'ta'}) async {
    final uri     = Uri.parse('$_voicebotUrl/tts');
    final headers = await _authHeaders();

    final response = await http.post(
      uri,
      headers: {...headers, 'Content-Type': 'application/json'},
      body: jsonEncode({'text': text, 'language': language}),
    );

    if (response.statusCode != 200) {
      throw Exception('TTS API ${response.statusCode}');
    }
    final mime =
        response.headers['content-type']?.split(';').first ?? 'audio/mpeg';
    String? spokenText;
    final encoded = response.headers['x-spoken-text'];
    if (encoded != null && encoded.isNotEmpty) {
      try {
        spokenText = utf8.decode(base64.decode(encoded));
      } catch (_) {}
    }
    return TtsAudio(response.bodyBytes, mime, spokenText: spokenText);
  }

  // ── Advisories tab ─────────────────────────────────────────────────────────

  /// Fetch the Advisories tab bundle in one call:
  /// {weather: {...}, market_prices: [...], bulletin: {...}, contacts: {...}}.
  /// Pass the farmer's current [crops] so market prices reflect profile edits
  /// immediately (the server's stored profile is behind a cache + sync delay).
  Future<Map<String, dynamic>> fetchAdvisories({List<String>? crops}) async {
    final uri = Uri.parse('$_voicebotUrl/advisories').replace(
      queryParameters:
          crops != null ? {'crops': crops.join(',')} : null,
    );
    final headers = await _authHeaders();

    final response = await http.get(uri, headers: headers);
    if (response.statusCode != 200) {
      throw Exception('Advisories API ${response.statusCode}');
    }
    return jsonDecode(response.body) as Map<String, dynamic>;
  }

  // ── App/UI telemetry ───────────────────────────────────────────────────────

  /// Batched UI events for the research metrics log. See AppEvents.
  Future<void> sendAppEvents(List<Map<String, dynamic>> events) async {
    if (events.isEmpty) return;
    final headers = await _authHeaders();
    final response = await http.post(
      Uri.parse('$_voicebotUrl/app_events'),
      headers: {...headers, 'Content-Type': 'application/json'},
      body: jsonEncode({'events': events}),
    );
    if (response.statusCode != 200) {
      throw Exception('app_events ${response.statusCode}');
    }
  }

  // ── Profile sync ───────────────────────────────────────────────────────────

  /// Sync stable profile to voicebot so it can personalise responses.
  /// Called after onboarding and profile edits. Firestore is the source of truth;
  /// this sync is best-effort (failures are safe to ignore).
  Future<void> syncProfile(FarmerProfile profile) async {
    if (profile.uid.isEmpty) return;
    final uri     = Uri.parse('$_voicebotUrl/profile');
    final headers = await _authHeaders();

    await http.post(
      uri,
      headers: {...headers, 'Content-Type': 'application/json'},
      body: jsonEncode(profile.toApiJson()),
    );
  }

  void clearSession() => _sessionId = null;

  /// Moves the farmer's GCS folder to deleted_farmers/ and triggers an alert email.
  /// Call this BEFORE deleting the Firebase Auth user.
  Future<void> deleteAccount(String uid) async {
    final uri     = Uri.parse('$_voicebotUrl/delete_account');
    final headers = await _authHeaders();

    final response = await http.post(
      uri,
      headers: {...headers, 'Content-Type': 'application/json'},
      body: jsonEncode({'farmer_id': uid}),
    );

    if (response.statusCode != 200) {
      throw Exception('Delete account API ${response.statusCode}: ${response.body}');
    }
  }
}

/// TTS payload: raw audio plus the mime type the player needs.
class TtsAudio {
  final Uint8List bytes;
  final String mime;          // 'audio/wav' (Gemini) or 'audio/mpeg'
  final String? spokenText;   // set when the backend translated before speaking
  TtsAudio(this.bytes, this.mime, {this.spokenText});
}

// ── Response model ─────────────────────────────────────────────────────────────

class VoiceResponse {
  final String transcript; // STT result — what the farmer said
  final String response;   // Vaani's reply (or error message if sttError is true)
  final String? sessionId;
  final bool sttError;     // true = STT failed; response is a user-facing error message

  VoiceResponse({
    required this.transcript,
    required this.response,
    this.sessionId,
    this.sttError = false,
  });

  factory VoiceResponse.fromJson(Map<String, dynamic> json) {
    return VoiceResponse(
      transcript: json['transcript'] as String? ?? '',
      response:   json['response']   as String? ?? '',
      sessionId:  json['session_id'] as String?,
      sttError:   json['stt_error']  as bool?   ?? false,
    );
  }
}
