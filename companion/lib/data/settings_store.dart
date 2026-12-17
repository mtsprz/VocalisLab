import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';

/// Ajustes persistentes sin dependencias (JSON en documentos):
/// solo-WiFi, retención local en días y perfil de "Mi voz" (solo números:
/// mediana en Hz y dispersión en semitonos; el audio de muestra se borra).
class AppSettings {
  bool wifiOnly;
  int localRetentionDays;
  double? vozFonoHz;
  double? vozFonoSdSt;

  /// Huella vocal (timbre) de "Mi voz" y modelo con que se calculó.
  Float32List? vozFonoHuella;
  String? vozFonoModelo;

  /// Tema: 'sistema' (sigue al teléfono/PC), 'claro' u 'oscuro' (modo noche).
  String tema;

  /// Versión del archivo de ajustes. En la 2 "solo Wi-Fi" pasó a venir
  /// apagado: con solo Wi-Fi, en el consultorio con datos móviles las
  /// sesiones quedaban sin subir.
  static const int version = 2;

  AppSettings({
    this.wifiOnly = false,
    this.localRetentionDays = 30,
    this.vozFonoHz,
    this.vozFonoSdSt,
    this.vozFonoHuella,
    this.vozFonoModelo,
    this.tema = 'sistema',
  });

  bool get tienePerfilVoz => vozFonoHz != null && vozFonoHz! > 0;

  static Future<File> _file() async {
    final d = await getApplicationDocumentsDirectory();
    return File(p.join(d.path, 'ajustes.json'));
  }

  static Future<AppSettings> load() async {
    try {
      final f = await _file();
      if (!await f.exists()) return AppSettings();
      final m = jsonDecode(await f.readAsString()) as Map<String, dynamic>;
      // Antes de la versión 2 el "solo Wi-Fi" venía prendido de fábrica y
      // se guardaba así aunque nadie lo eligiera: se apaga una vez.
      final v = (m['ajustesVersion'] as int?) ?? 1;
      return AppSettings(
        wifiOnly: v >= 2 ? ((m['wifiOnly'] as bool?) ?? false) : false,
        localRetentionDays: (m['localRetentionDays'] as int?) ?? 30,
        vozFonoHz: (m['vozFonoHz'] as num?)?.toDouble(),
        vozFonoSdSt: (m['vozFonoSdSt'] as num?)?.toDouble(),
        vozFonoHuella: m['vozFonoHuella'] is String
            ? Float32List.view(base64Decode(m['vozFonoHuella'] as String).buffer)
            : null,
        vozFonoModelo: m['vozFonoModelo'] as String?,
        tema: (m['tema'] as String?) ?? 'sistema',
      );
    } catch (_) {
      return AppSettings();
    }
  }

  /// Guarda de forma atómica: escribe un temporal y lo renombra, así un
  /// corte de luz a mitad de la escritura no deja el archivo roto (y no se
  /// pierde el perfil "Mi voz").
  Future<void> save() async {
    final f = await _file();
    final tmp = File('${f.path}.tmp');
    await tmp.writeAsString(jsonEncode({
      'ajustesVersion': version,
      'wifiOnly': wifiOnly,
      'localRetentionDays': localRetentionDays,
      if (vozFonoHz != null) 'vozFonoHz': vozFonoHz,
      if (vozFonoSdSt != null) 'vozFonoSdSt': vozFonoSdSt,
      if (vozFonoHuella != null)
        'vozFonoHuella': base64Encode(vozFonoHuella!.buffer.asUint8List(
            vozFonoHuella!.offsetInBytes, vozFonoHuella!.lengthInBytes,),),
      if (vozFonoModelo != null) 'vozFonoModelo': vozFonoModelo,
      'tema': tema,
    }), flush: true,);
    await tmp.rename(f.path);
  }
}
