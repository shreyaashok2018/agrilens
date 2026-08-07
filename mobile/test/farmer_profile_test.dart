// Unit tests for FarmerProfile — serialization, validation, reference data.
// Run with: flutter test

import 'package:flutter_test/flutter_test.dart';
import 'package:agrilens/models/farmer_profile.dart';

void main() {
  group('hasBasicInfo', () {
    test('false for empty profile', () {
      expect(FarmerProfile.empty('u1').hasBasicInfo, isFalse);
    });

    test('false with name but no crops or livestock', () {
      final p = FarmerProfile(uid: 'u1', name: 'Murugan');
      expect(p.hasBasicInfo, isFalse);
    });

    test('false with whitespace-only name', () {
      final p = FarmerProfile(uid: 'u1', name: '   ', primaryCrops: ['rice']);
      expect(p.hasBasicInfo, isFalse);
    });

    test('true with name + crop', () {
      final p = FarmerProfile(uid: 'u1', name: 'Murugan', primaryCrops: ['rice']);
      expect(p.hasBasicInfo, isTrue);
    });

    test('true with name + livestock only', () {
      final p =
          FarmerProfile(uid: 'u1', name: 'Murugan', primaryLivestock: ['goat']);
      expect(p.hasBasicInfo, isTrue);
    });
  });

  group('toApiJson', () {
    test('omits null and empty fields', () {
      final json = FarmerProfile.empty('u1').toApiJson();
      expect(json.keys, unorderedEquals(['farmer_id', 'language']));
    });

    test('includes all populated fields with backend field names', () {
      final p = FarmerProfile(
        uid: 'u1',
        name: 'Murugan',
        taluk: 'Vellore',
        farmSizeAcres: 2.5,
        soilTypes: ['red', 'sandy_loam'],
        primaryCrops: ['rice', 'custom:Ragi'],
        primaryLivestock: ['goat'],
        language: 'ta',
      );
      final json = p.toApiJson();
      expect(json['farmer_id'], 'u1');
      expect(json['farm_size_acres'], 2.5);
      expect(json['soil_type'], ['red', 'sandy_loam']);
      expect(json['crops_sown'], ['rice', 'custom:Ragi']);
      expect(json['livestock'], ['goat']);
      expect(json['taluk'], 'Vellore');
    });

    test('never sends name — stays in Firestore only (2026-08)', () {
      final p = FarmerProfile(uid: 'u1', name: 'Murugan', primaryCrops: ['rice']);
      expect(p.toApiJson().containsKey('name'), isFalse);
    });
  });

  group('fromFirestore', () {
    test('round-trips snake_case fields', () {
      final p = FarmerProfile.fromFirestore('u1', {
        'name': 'Murugan',
        'farm_size_acres': 3, // Firestore may store int
        'soil_type': ['black', 'red'],
        'primary_crops': ['groundnut'],
        'primary_livestock': ['cattle'],
        'language': 'en',
        'profile_complete': true,
      });
      expect(p.name, 'Murugan');
      expect(p.farmSizeAcres, 3.0); // int → double
      expect(p.soilTypes, ['black', 'red']);
      expect(p.primaryCrops, ['groundnut']);
      expect(p.language, 'en');
      expect(p.profileComplete, isTrue);
    });

    test('legacy single-string soil_type is read as a one-item list', () {
      // Profiles saved before soil became multi-select stored 'soil_type'
      // as a plain string — they must still load.
      final p = FarmerProfile.fromFirestore('u1', {'soil_type': 'red'});
      expect(p.soilTypes, ['red']);
    });

    test('defaults for missing fields', () {
      final p = FarmerProfile.fromFirestore('u1', {});
      expect(p.language, 'ta');
      expect(p.profileComplete, isFalse);
      expect(p.primaryCrops, isEmpty);
    });
  });

  group('reference data', () {
    test('crop keys are unique', () {
      final keys = kCrops.map((e) => e.$1).toList();
      expect(keys.toSet().length, keys.length);
    });

    test('livestock keys are unique', () {
      final keys = kLivestock.map((e) => e.$1).toList();
      expect(keys.toSet().length, keys.length);
    });

    test('soil type keys are unique', () {
      final keys = kSoilTypes.map((e) => e.$1).toList();
      expect(keys.toSet().length, keys.length);
    });
  });
}
