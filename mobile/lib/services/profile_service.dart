import 'package:cloud_firestore/cloud_firestore.dart';
import '../models/farmer_profile.dart';

/// Firestore-backed profile store for farmers.
/// Document path: farmers/{uid}
class ProfileService {
  static final _db = FirebaseFirestore.instance;
  static const _col = 'farmers';

  /// Load a farmer's profile. Returns null if they haven't completed onboarding.
  ///
  /// A "missing or incomplete" first read is double-checked against the
  /// server: right after sign-in the local view can be a latency-compensated
  /// partial doc (the consent-timestamp merge write applied before the real
  /// doc has been fetched) or a stale cache — routing an existing farmer to
  /// onboarding on that basis would let their next save clobber the real
  /// profile. Onboarding is only ever entered on server-confirmed absence;
  /// if the server is unreachable this throws and AuthGate shows the retry
  /// screen instead.
  static Future<FarmerProfile?> load(String uid) async {
    var doc = await _db.collection(_col).doc(uid).get();
    if (doc.data()?['profile_complete'] != true) {
      doc = await _db
          .collection(_col)
          .doc(uid)
          .get(const GetOptions(source: Source.server));
    }
    if (!doc.exists || doc.data() == null) return null;
    return FarmerProfile.fromFirestore(uid, doc.data()!);
  }

  /// Save (merge) profile to Firestore. Call after every onboarding step or profile edit.
  static Future<void> save(FarmerProfile profile) async {
    await _db
        .collection(_col)
        .doc(profile.uid)
        .set(profile.toFirestore(), SetOptions(merge: true));
  }

  /// Record that the farmer accepted the research consent form.
  /// Writes consent_given_at (server timestamp) to farmers/{uid}.
  /// Safe to call on first sign-in when the rest of the doc doesn't exist yet.
  static Future<void> saveConsentTimestamp(String uid) async {
    await _db.collection(_col).doc(uid).set(
      {'consent_given_at': FieldValue.serverTimestamp()},
      SetOptions(merge: true),
    );
  }

  /// Real-time profile stream — use in ProfileScreen to reflect remote edits.
  static Stream<FarmerProfile?> stream(String uid) {
    return _db.collection(_col).doc(uid).snapshots().map((snap) {
      if (!snap.exists || snap.data() == null) return null;
      return FarmerProfile.fromFirestore(uid, snap.data()!);
    });
  }
}
