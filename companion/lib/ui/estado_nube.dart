import 'package:flutter/material.dart';

import '../app.dart';
import '../sync/sincronizar.dart';

/// Qué significa cada estado local, en palabras del consultorio.
/// La grabación está a salvo en el equipo desde el primer segundo; esto dice
/// si además ya llegó a Vocalis Lab.
String estadoLegible(String status, {String error = ''}) => switch (status) {
      'recording' => 'Grabación interrumpida: guardada en este equipo, falta recuperarla',
      'ready' || 'queued' => 'Guardada en este equipo. Falta subirla',
      'uploading' || 'confirming' => 'Guardada en este equipo. Subiendo a la nube…',
      'watching' => 'En la nube. Vocalis Lab la está procesando',
      'synced' => 'Lista en Vocalis Lab',
      'error' => error.startsWith('ACCION_REQUERIDA:')
          ? 'Guardada en este equipo. Necesita que hagas algo para subirla'
          : 'Guardada en este equipo. No se pudo subir todavía; se reintenta sola',
      _ => status,
    };

/// Resumen para la barra de arriba: cuántas sesiones están solo en el equipo.
({int soloEquipo, int procesando, int accion}) contarPendientes(
    List<Map<String, dynamic>> filas,) {
  var solo = 0, proc = 0, acc = 0;
  for (final f in filas) {
    final st = '${f['status']}';
    final err = '${f['error_detail'] ?? ''}';
    if (st == 'watching') {
      proc++;
    } else if (err.startsWith('ACCION_REQUERIDA:')) {
      acc++;
    } else {
      solo++;
    }
  }
  return (soloEquipo: solo, procesando: proc, accion: acc);
}

/// Barra fija arriba de todas las pestañas: se ve siempre si hay algo que
/// todavía no llegó a Vocalis Lab.
class EstadoNubeBanner extends StatelessWidget {
  final Deps deps;
  final VoidCallback onVerSincronizar;
  const EstadoNubeBanner({super.key, required this.deps, required this.onVerSincronizar});

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<int>(
      valueListenable: cambiosSync,
      builder: (_, __, ___) => FutureBuilder<List<Map<String, dynamic>>>(
        future: deps.store.pendientes(),
        builder: (context, snap) {
          final filas = snap.data ?? const [];
          if (filas.isEmpty) return const SizedBox.shrink();
          final c = contarPendientes(filas);
          final String texto;
          final Color color;
          if (c.accion > 0) {
            texto = c.accion == 1
                ? '1 sesión necesita que hagas algo para subirla'
                : '${c.accion} sesiones necesitan que hagas algo para subirlas';
            color = Colors.red;
          } else if (c.soloEquipo > 0) {
            texto = c.soloEquipo == 1
                ? '1 sesión guardada en este equipo, falta subirla. Se sube sola cuando hay internet'
                : '${c.soloEquipo} sesiones guardadas en este equipo, falta subirlas. Se suben solas cuando hay internet';
            color = Colors.orange;
          } else {
            texto = c.procesando == 1
                ? '1 sesión ya está en la nube y se está procesando'
                : '${c.procesando} sesiones ya están en la nube y se están procesando';
            color = Colors.blue;
          }
          return Material(
            color: color.withValues(alpha: 0.12),
            child: InkWell(
              onTap: onVerSincronizar,
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                child: Row(children: [
                  Icon(c.soloEquipo > 0 || c.accion > 0 ? Icons.save : Icons.cloud_done,
                      color: color,),
                  const SizedBox(width: 10),
                  Expanded(child: Text(texto, style: const TextStyle(fontSize: 15))),
                  const Icon(Icons.chevron_right),
                ],),
              ),
            ),
          );
        },
      ),
    );
  }
}
