import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:vocalis_companion/core/audio/compressor.dart';
import 'package:vocalis_companion/sync/respaldo_nube.dart';
import 'package:vocalis_companion/sync/tus_client.dart';

class _CompresorFalso implements AudioCompressor {
  int llamadas = 0;
  @override
  Future<String> compressToM4a(
      {required String wavPath, required String outPath, int bitrateKbps = 48,}) async {
    llamadas++;
    await File(outPath).writeAsBytes(List.filled(100, 1));
    return outPath;
  }
}

class _TusFalso implements TusGateway {
  final List<String> subidos = [];
  bool fallar = false;
  final Set<String> yaEstan = {};
  @override
  Future<String> create(String uploadUrl, int length, String filename,
      {String mime = 'application/octet-stream',}) async {
    if (fallar) throw const TusException('sin red');
    if (yaEstan.contains(uploadUrl)) throw const TusYaSubido();
    return uploadUrl;
  }

  @override
  Future<int> offset(String locationUrl, {required String bearerToken}) async => 0;

  @override
  Future<int> uploadFile(String locationUrl, File file,
      {int offset = 0, required String bearerToken, void Function(int sent, int total)? onProgress,}) async {
    subidos.add(locationUrl);
    return file.lengthSync();
  }
}

void main() {
  late Directory dir;
  late _TusFalso tus;
  late _CompresorFalso comp;
  late List<Map<String, dynamic>> firmas;
  var red = true;

  RespaldoNube nuevo() => RespaldoNube(
        dsid: 'ses-prueba',
        meta: {'patient_id': 'pac-inventado'},
        tmpDir: '${dir.path}/tmp',
        firmar: (b) async {
          firmas.add(b);
          return {'upload_url': 'https://x/${b['pieza']}'};
        },
        tus: tus,
        leerToken: () async => 'tok',
        compresor: () => comp,
        puedeSubir: () async => red,
      );

  String bloque(int i) {
    final f = File('${dir.path}/b$i.wav')..writeAsBytesSync(List.filled(200, 0));
    return f.path;
  }

  setUp(() {
    dir = Directory.systemTemp.createTempSync('respaldo');
    tus = _TusFalso();
    comp = _CompresorFalso();
    firmas = [];
    red = true;
  });
  tearDown(() => dir.deleteSync(recursive: true));

  test('sube cada bloque al cerrarse y los datos una sola vez', () async {
    final r = nuevo();
    r.bloqueListo(bloque(0), 0);
    await r.esperar();
    r.bloqueListo(bloque(1), 1);
    await r.esperar();
    expect(r.subidos, 2);
    expect(tus.subidos, ['https://x/0', 'https://x/meta', 'https://x/1']);
    expect(firmas.where((f) => f['pieza'] == 'meta').length, 1);
    expect(firmas.first['mime'], 'audio/mp4');
    // No quedan archivos temporales.
    expect(Directory('${dir.path}/tmp').listSync(), isEmpty);
  });

  test('sin red no sube; con el próximo bloque se pone al día en orden', () async {
    final r = nuevo();
    red = false;
    r.bloqueListo(bloque(0), 0);
    await r.esperar();
    expect(r.subidos, 0);
    red = true;
    r.bloqueListo(bloque(1), 1);
    await r.esperar();
    expect(r.subidos, 2);
    expect(tus.subidos.first, 'https://x/0');
  });

  test('si falla la subida queda pendiente y se reintenta', () async {
    final r = nuevo();
    tus.fallar = true;
    r.bloqueListo(bloque(0), 0);
    await r.esperar();
    expect(r.subidos, 0);
    tus.fallar = false;
    r.bloqueListo(bloque(1), 1);
    await r.esperar();
    expect(r.subidos, 2);
  });

  test('un bloque que ya estaba en la nube cuenta como subido', () async {
    final r = nuevo();
    tus.yaEstan.add('https://x/0');
    r.bloqueListo(bloque(0), 0);
    await r.esperar();
    expect(r.subidos, 1);
  });

  test('al detener no sube nada más', () async {
    final r = nuevo();
    r.detener();
    r.bloqueListo(bloque(0), 0);
    await r.esperar();
    expect(r.subidos, 0);
    expect(comp.llamadas, 0);
  });
}
