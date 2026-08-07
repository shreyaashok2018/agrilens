import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_spinkit/flutter_spinkit.dart';

import '../models/farmer_profile.dart';
import '../services/api_service.dart';
import '../services/audio_service.dart';
import '../services/app_events.dart';

enum _State { idle, recording, thinking }

/// Synchronous STT (Google Cloud `recognize`) rejects audio much past a
/// minute, so recordings auto-stop just under that limit.
const int kMaxRecordSeconds = 55;

class ChatMessage {
  String text;          // mutable: replays after a language toggle update it
  final bool isUser;
  final bool isError;   // STT failure or similar — rendered with a retry chip
  /// Cached TTS audio. Long answers are split into clips so speech can start
  /// on the first sentence while the rest is still synthesizing.
  List<TtsAudio> ttsClips = [];
  String? ttsLang;      // language the cached audio was generated in

  ChatMessage({
    required this.text,
    required this.isUser,
    this.isError = false,
  });
}

class HomeScreen extends StatefulWidget {
  final FarmerProfile profile;
  final bool firstRun; // if true, show a welcome message on first load
  /// NavShell switches to the Profile tab when the incomplete-profile
  /// banner is tapped.
  final VoidCallback? onGoToProfile;

  const HomeScreen({
    super.key,
    required this.profile,
    this.firstRun = false,
    this.onGoToProfile,
  });

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  final ApiService   _api   = ApiService();
  final AudioService _audio = AudioService();
  final _textCtrl           = TextEditingController();
  final _scrollCtrl         = ScrollController();

  _State _state = _State.idle;
  final List<ChatMessage> _messages = [];
  String? _error;

  // TTS playback is independent of _state so the farmer can keep typing or
  // start a new recording while Vaani is still speaking.
  int? _speakingIndex;   // red "speaking" sign — set ONLY while audio plays
  int? _preparingIndex;  // brief spinner while the TTS clip is being fetched
  int  _playGen = 0;     // bumped on every play/stop to cancel stale playbacks

  Timer? _recordTimer;
  int _recordSeconds = 0;

  bool get _isTamil => widget.profile.language == 'ta';

  @override
  void initState() {
    super.initState();
    _textCtrl.addListener(() => setState(() {}));
    if (widget.firstRun) {
      WidgetsBinding.instance.addPostFrameCallback((_) => _showGreeting());
    }
  }

  @override
  void dispose() {
    _recordTimer?.cancel();
    _audio.dispose();
    _textCtrl.dispose();
    _scrollCtrl.dispose();
    super.dispose();
  }

  // ── Greeting ────────────────────────────────────────────────────────────────

  void _showGreeting() {
    final name  = widget.profile.name;
    final crops = widget.profile.primaryCrops;

    final String greeting;
    if (_isTamil) {
      final cropText = crops.isEmpty
          ? ''
          : ' உங்கள் ${_cropDisplayList(crops)} பயிர் பற்றி கேட்கலாம்.';
      greeting = name != null && name.isNotEmpty
          ? 'வணக்கம் $name! நான் வாணி, உங்கள் AgriLens உதவியாளர்.$cropText கீழே மைக்கை தட்டிப் பேசுங்கள்.'
          : 'வணக்கம்! நான் வாணி, உங்கள் AgriLens உதவியாளர். கீழே மைக்கை தட்டிப் பேசுங்கள்.';
    } else {
      final cropText = crops.isEmpty
          ? ''
          : ' You can ask about your ${_cropDisplayList(crops)}.';
      greeting = name != null && name.isNotEmpty
          ? 'Hello $name! I\'m Vaani, your AgriLens assistant.$cropText Tap the mic below and speak.'
          : 'Hello! I\'m Vaani, your AgriLens assistant. Tap the mic below and speak.';
    }

    setState(() => _messages.add(ChatMessage(text: greeting, isUser: false)));
    _scrollToBottom();
  }

  /// Crop names for the greeting, reusing the bilingual labels in [kCrops]
  /// ('நிலக்கடலை (Groundnut)') instead of a second hand-maintained map.
  String _cropDisplayList(List<String> keys) {
    String labelFor(String key) {
      if (key.startsWith('custom:')) return key.substring(7);
      final entry = kCrops.where((e) => e.$1 == key);
      if (entry.isEmpty) return key;
      final label = entry.first.$2; // e.g. 'நிலக்கடலை (Groundnut)'
      final paren = label.indexOf(' (');
      if (paren == -1) return label;
      return _isTamil
          ? label.substring(0, paren)
          : label.substring(paren + 2, label.length - 1);
    }

    return keys.take(3).map(labelFor).join(', ');
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollCtrl.hasClients) {
        _scrollCtrl.animateTo(
          _scrollCtrl.position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
    });
  }

  // ── TTS playback (non-blocking) ────────────────────────────────────────────

  Future<void> _stopSpeaking() async {
    _playGen++; // cancels any in-flight _playMessage (fetch or playback loop)
    await _audio.stopPlayback();
    if (mounted && (_speakingIndex != null || _preparingIndex != null)) {
      setState(() { _speakingIndex = null; _preparingIndex = null; });
    }
  }

  /// Plays the TTS audio for the message at [index], fetching it first if
  /// needed. Autoplay can be blocked by the browser before the first user
  /// gesture — failures are silent and the 🔊 button stays available.
  ///
  /// The whole reply is spoken as ONE clip: Chirp3-HD is fast (~1s), and a
  /// single utterance keeps natural prosody — splitting rushed the opening
  /// words. Replaying after a language toggle refetches; the backend
  /// translates mismatched text so the voice, and the bubble, follow the
  /// current language.
  Future<void> _playMessage(int index) async {
    final msg  = _messages[index];
    final lang = widget.profile.language;

    await _stopSpeaking();
    if (!mounted) return;
    final gen = ++_playGen;                       // this invocation's token
    setState(() => _preparingIndex = index);      // spinner while fetching, not red

    // Flip from "preparing" spinner to the red "speaking" sign at the exact
    // moment audio is about to play — so the indicator matches when sound
    // actually starts, not seconds earlier during the fetch.
    void markSpeaking() {
      if (mounted && _speakingIndex != index) {
        setState(() { _preparingIndex = null; _speakingIndex = index; });
      }
    }

    try {
      if (msg.ttsClips.isEmpty || msg.ttsLang != lang) {
        final TtsAudio clip;
        try {
          clip = await _api.fetchTts(msg.text, language: lang);
        } catch (_) {
          return; // fetch failed — text stays visible
        }
        if (gen != _playGen) return;              // stopped / superseded
        msg.ttsClips = [clip];
        msg.ttsLang  = lang;
        // If the backend translated (toggle changed since the reply), show the
        // spoken text so the bubble matches the audio.
        if (clip.spokenText != null && clip.spokenText!.isNotEmpty && mounted) {
          setState(() => msg.text = clip.spokenText!);
        }
      }

      for (final clip in msg.ttsClips) {
        if (gen != _playGen) return;
        markSpeaking();
        await _audio.playTtsAudio(clip.bytes, mimeType: clip.mime);
      }
    } catch (_) {
      // Browser blocked autoplay (NotAllowedError) or playback failed.
    } finally {
      if (mounted && gen == _playGen) {
        setState(() { _speakingIndex = null; _preparingIndex = null; });
      }
    }
  }

  // ── Response handling ──────────────────────────────────────────────────────

  Future<void> _handleResponse(VoiceResponse resp) async {
    if (resp.transcript.isNotEmpty) {
      _messages.add(ChatMessage(text: resp.transcript, isUser: true));
    }
    final botIndex = _messages.length;
    setState(() {
      _messages.add(ChatMessage(
        text: resp.response,
        isUser: false,
        isError: resp.sttError,
      ));
      _state = _State.idle;
      _error = null;
    });
    _scrollToBottom();

    // Speak the reply without blocking the input row — the farmer can ask
    // the next question while Vaani is still talking.
    unawaited(_playMessage(botIndex));
  }

  // ── Recording (tap to start / tap to stop) ─────────────────────────────────

  Future<void> _toggleRecording() async {
    if (_state == _State.recording) {
      await _finishRecording();
    } else if (_state == _State.idle) {
      await _startRecording();
    }
  }

  Future<void> _startRecording() async {
    await _stopSpeaking();
    setState(() { _state = _State.recording; _error = null; _recordSeconds = 0; });
    try {
      await _audio.startRecording();
      _recordTimer = Timer.periodic(const Duration(seconds: 1), (_) {
        if (!mounted) return;
        setState(() => _recordSeconds++);
        if (_recordSeconds >= kMaxRecordSeconds) _finishRecording();
      });
    } catch (e) {
      setState(() { _state = _State.idle; _error = _friendlyError(e, micStage: true); });
    }
  }

  Future<void> _finishRecording() async {
    if (_state != _State.recording) return;
    _recordTimer?.cancel();
    _recordTimer = null;
    AppEvents.log('recording', ms: _recordSeconds * 1000);
    setState(() => _state = _State.thinking);
    final t0 = DateTime.now();
    try {
      final bytes = await _audio.stopRecording();
      final resp  = await _api.sendVoice(bytes, _audio.mimeType,
          language: widget.profile.language);
      // Client-perceived latency vs server total_ms = network overhead
      AppEvents.log('voice_turn',
          ms: DateTime.now().difference(t0).inMilliseconds,
          tag: resp.sttError ? 'stt_error' : 'ok');
      await _handleResponse(resp);
    } catch (e) {
      AppEvents.log('voice_turn',
          ms: DateTime.now().difference(t0).inMilliseconds, tag: 'error');
      setState(() { _state = _State.idle; _error = _friendlyError(e); });
    }
  }

  // ── Text send ──────────────────────────────────────────────────────────────

  Future<void> _sendText() async {
    final text = _textCtrl.text.trim();
    if (text.isEmpty || _state != _State.idle) return;
    await _stopSpeaking();
    _textCtrl.clear();
    setState(() {
      _messages.add(ChatMessage(text: text, isUser: true));
      _state = _State.thinking;
      _error = null;
    });
    _scrollToBottom();
    final t0 = DateTime.now();
    try {
      final resp =
          await _api.sendText(text, language: widget.profile.language);
      AppEvents.log('text_turn',
          ms: DateTime.now().difference(t0).inMilliseconds, tag: 'ok');
      await _handleResponse(resp);
    } catch (e) {
      AppEvents.log('text_turn',
          ms: DateTime.now().difference(t0).inMilliseconds, tag: 'error');
      setState(() { _state = _State.idle; _error = _friendlyError(e); });
    }
  }

  /// Turns an exception into a farmer-readable message. [micStage] is true
  /// when the error happened while starting the mic (permission/device
  /// problems) rather than while talking to the server.
  String _friendlyError(Object e, {bool micStage = false}) {
    final raw = e.toString();
    final msg = raw.toLowerCase();
    // Chrome throws "NotAllowedError: Permission denied" — match variants
    // case-insensitively.
    if (msg.contains('permission') ||
        msg.contains('notallowed') ||
        msg.contains('notfounderror')) {
      return _isTamil
          ? 'மைக் அனுமதி தேவை — உலாவியின் மேல்பட்டியில் மைக்கை அனுமதிக்கவும்.'
          : 'Microphone permission needed — allow the mic in your browser\'s address bar.';
    }
    if (micStage) {
      return (_isTamil
              ? 'மைக்கை தொடங்க முடியவில்லை. '
              : 'Could not start the microphone. ') +
          _shortDetail(raw);
    }
    return (_isTamil
            ? 'இணைப்பு பிழை. மீண்டும் முயற்சிக்கவும். '
            : 'Connection problem. Please try again. ') +
        _shortDetail(raw);
  }

  /// Short technical hint (e.g. "Voice API 401") so failures are diagnosable
  /// during the pilot without opening browser devtools.
  String _shortDetail(String raw) {
    final cleaned = raw.replaceFirst('Exception: ', '');
    return '(${cleaned.length > 60 ? '${cleaned.substring(0, 60)}…' : cleaned})';
  }

  // ── Build ──────────────────────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    final green = Theme.of(context).colorScheme.primary;

    // AppBar is owned by NavShell — no AppBar here.
    return Scaffold(
      backgroundColor: const Color(0xFFF5F5F0),
      body: Column(
        children: [
          if (!widget.profile.hasBasicInfo) _incompleteProfileBanner(),

          // ── Chat messages ─────────────────────────────────────────────────
          Expanded(
            child: _messages.isEmpty ? _emptyState(green) : _messageList(green),
          ),

          // ── Error bar ─────────────────────────────────────────────────────
          if (_error != null)
            Container(
              color: Colors.red.shade50,
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              child: Row(children: [
                const Icon(Icons.error_outline, color: Colors.red, size: 18),
                const SizedBox(width: 8),
                Expanded(child: Text(_error!,
                    style: const TextStyle(color: Colors.red, fontSize: 13))),
                IconButton(
                  icon: const Icon(Icons.close, size: 18),
                  onPressed: () => setState(() => _error = null),
                ),
              ]),
            ),

          _inputRow(green),
        ],
      ),
    );
  }

  Widget _incompleteProfileBanner() {
    return Material(
      color: const Color(0xFFFFF3CD),
      child: InkWell(
        // Actually take the farmer to the Profile tab instead of just
        // telling them to go there.
        onTap: widget.onGoToProfile,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          child: Row(children: [
            const Icon(Icons.info_outline, size: 16, color: Color(0xFF856404)),
            const SizedBox(width: 8),
            Expanded(child: Text(
              _isTamil
                  ? 'சுயவிவரம் முழுமையாக இல்லை — தட்டி நிரப்பவும்.'
                  : 'Your profile is incomplete — tap to fill it in.',
              style: const TextStyle(fontSize: 13.5, color: Color(0xFF856404)),
            )),
            const Icon(Icons.arrow_forward_ios, size: 12, color: Color(0xFF856404)),
          ]),
        ),
      ),
    );
  }

  Widget _emptyState(Color green) {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.mic_rounded, size: 64, color: green.withOpacity(0.3)),
          const SizedBox(height: 12),
          Text(_isTamil ? 'நிலத்தின் குரல் — வாணி' : 'Vaani — voice of the land',
              style: TextStyle(color: green.withOpacity(0.6), fontSize: 17)),
          const SizedBox(height: 4),
          Text(
            _isTamil
                ? 'கீழே மைக்கை தட்டிப் பேசுங்கள்'
                : 'Tap the mic below and speak',
            style: const TextStyle(color: Colors.black38, fontSize: 14),
          ),
        ],
      ),
    );
  }

  Widget _messageList(Color green) {
    return ListView.builder(
      controller: _scrollCtrl,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      itemCount: _messages.length + (_state == _State.thinking ? 1 : 0),
      itemBuilder: (ctx, i) {
        if (i == _messages.length) {
          return Align(
            alignment: Alignment.centerLeft,
            child: Container(
              margin: const EdgeInsets.only(top: 8, bottom: 4),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(16),
              ),
              child: SpinKitThreeBounce(color: green, size: 20),
            ),
          );
        }
        return _MessageBubble(
          message: _messages[i],
          green: green,
          isSpeaking: _speakingIndex == i,
          isPreparing: _preparingIndex == i,
          onSpeakerTap: _messages[i].isUser
              ? null
              : () {
                  if (_speakingIndex == i || _preparingIndex == i) {
                    _stopSpeaking();
                  } else {
                    AppEvents.log('tts_replay');   // farmer replays = signal audio was missed
                    _playMessage(i);
                  }
                },
          onRetry: _messages[i].isError && _state == _State.idle
              ? () {
                  AppEvents.log('stt_retry_tap');
                  _startRecording();
                }
              : null,
          retryLabel: _isTamil ? 'மீண்டும் முயற்சி' : 'Try again',
        );
      },
    );
  }

  Widget _inputRow(Color green) {
    final recording = _state == _State.recording;
    final secondsLeft = kMaxRecordSeconds - _recordSeconds;

    return Container(
      color: Colors.white,
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      child: SafeArea(
        top: false,
        child: Row(children: [
          Expanded(
            child: recording
                ? Row(children: [
                    const Icon(Icons.fiber_manual_record,
                        color: Colors.red, size: 14),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        _isTamil
                            ? 'பேசுங்கள்… முடிந்ததும் மீண்டும் தட்டவும் (${secondsLeft} வினாடி)'
                            : 'Speak… tap again when done (${secondsLeft}s)',
                        style: const TextStyle(fontSize: 14, color: Colors.black54),
                      ),
                    ),
                  ])
                : TextField(
                    controller: _textCtrl,
                    enabled: _state == _State.idle,
                    onSubmitted: (_) => _sendText(),
                    style: const TextStyle(fontSize: 15),
                    decoration: InputDecoration(
                      hintText: _isTamil ? 'தமிழில் எழுதுங்கள்…' : 'Type here…',
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(24),
                        borderSide: BorderSide.none,
                      ),
                      filled: true,
                      fillColor: const Color(0xFFF0F0EC),
                      contentPadding: const EdgeInsets.symmetric(
                          horizontal: 16, vertical: 10),
                    ),
                  ),
          ),
          const SizedBox(width: 8),
          if (!recording && _textCtrl.text.isNotEmpty)
            IconButton(
              icon: Icon(Icons.send_rounded, color: green),
              onPressed: _state == _State.idle ? _sendText : null,
            ),
          // Tap-to-toggle mic — more reliable than hold-to-record, which
          // cancels if the finger slides and never worked well on desktop.
          GestureDetector(
            onTap: _state == _State.thinking ? null : _toggleRecording,
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 150),
              width: 56, height: 56,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: recording
                    ? Colors.red
                    : (_state == _State.idle ? green : Colors.grey.shade300),
              ),
              child: Icon(
                recording ? Icons.stop_rounded : Icons.mic_rounded,
                color: Colors.white, size: 28,
              ),
            ),
          ),
        ]),
      ),
    );
  }
}

class _MessageBubble extends StatelessWidget {
  final ChatMessage message;
  final Color green;
  final bool isSpeaking;
  final bool isPreparing;
  final VoidCallback? onSpeakerTap;
  final VoidCallback? onRetry;
  final String retryLabel;

  const _MessageBubble({
    required this.message,
    required this.green,
    this.isSpeaking = false,
    this.isPreparing = false,
    this.onSpeakerTap,
    this.onRetry,
    this.retryLabel = 'Try again',
  });

  @override
  Widget build(BuildContext context) {
    final bubble = Container(
      margin: const EdgeInsets.symmetric(vertical: 4),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      constraints:
          BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.78),
      decoration: BoxDecoration(
        color: message.isUser
            ? green
            : (message.isError ? const Color(0xFFFFF0F0) : Colors.white),
        borderRadius: BorderRadius.only(
          topLeft:     const Radius.circular(16),
          topRight:    const Radius.circular(16),
          bottomLeft:  Radius.circular(message.isUser ? 16 : 4),
          bottomRight: Radius.circular(message.isUser ? 4 : 16),
        ),
        boxShadow: [
          BoxShadow(
              color: Colors.black.withOpacity(0.06),
              blurRadius: 4,
              offset: const Offset(0, 2)),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Flexible(
                child: Text(message.text,
                    style: TextStyle(
                      color: message.isUser ? Colors.white : Colors.black87,
                      fontSize: 16, height: 1.4,
                    )),
              ),
              // Speaker button on Vaani's bubbles — replays the answer, and
              // rescues the case where the browser blocked autoplay.
              if (onSpeakerTap != null) ...[
                const SizedBox(width: 6),
                InkWell(
                  onTap: onSpeakerTap,
                  borderRadius: BorderRadius.circular(14),
                  child: Padding(
                    padding: const EdgeInsets.all(2),
                    child: isPreparing
                        // Fetching the audio — a spinner, NOT the red sign,
                        // so "speaking" only shows once sound actually starts.
                        ? SizedBox(
                            width: 20, height: 20,
                            child: Padding(
                              padding: const EdgeInsets.all(2),
                              child: CircularProgressIndicator(
                                  strokeWidth: 2, color: green),
                            ),
                          )
                        : Icon(
                            isSpeaking
                                ? Icons.stop_circle_outlined
                                : Icons.volume_up_rounded,
                            size: 20,
                            color: isSpeaking ? Colors.red : green,
                          ),
                  ),
                ),
              ],
            ],
          ),
          if (onRetry != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: ActionChip(
                avatar: Icon(Icons.mic_rounded, size: 16, color: green),
                label: Text(retryLabel,
                    style: TextStyle(fontSize: 13, color: green)),
                onPressed: onRetry,
                backgroundColor: const Color(0xFFEAF7EE),
                side: BorderSide(color: green.withOpacity(0.4)),
              ),
            ),
        ],
      ),
    );

    return Align(
      alignment: message.isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: bubble,
    );
  }
}
