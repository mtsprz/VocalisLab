import React, { useState, useRef, useEffect } from 'react';
import {
  Mic, MicOff, Square, Play, Pause, Download, Loader2, FileText, Sparkles,
  AlertCircle, CheckCircle2, Stethoscope, User, Activity, Volume2, Save
} from 'lucide-react';
import { useClinical } from './ClinicalContext';
import InformeOrlUpload from './InformeOrlUpload';
import PitchMeterModule from './PitchMeterModule';
import {
  guardarBorrador, leerBorrador, borrarBorrador, jsonEstable, haceCuanto,
} from '../utils/borradorAnamnesis';

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

interface Props {
  pacienteId: string | null;
}

export default function AnamnesisModule({ pacienteId }: Props) {
  const clinical = useClinical();

  // Audio Recording & AudioContext state
  const [recording, setRecording] = useState(false);
  const [paused, setPaused] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [transcribing, setTranscribing] = useState(false);
  const [structuring, setStructuring] = useState(false);
  const [audioBlob, setAudioBlob] = useState<Blob | null>(null);
  const [transcripcion, setTranscripcion] = useState('');
  const [error, setError] = useState('');
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');

  // Guided Clinical Fields
  const [motivoConsulta, setMotivoConsulta] = useState(clinical.data.anamnesis.motivo_consulta || '');
  const [diagnosticoOrl, setDiagnosticoOrl] = useState(clinical.data.anamnesis.diagnostico_orl || '');
  const [metodoExploracion, setMetodoExploracion] = useState(clinical.data.anamnesis.metodo_exploracion || 'Nasal');
  const [demandaVocalHoras, setDemandaVocalHoras] = useState<number>(clinical.data.paciente.demanda_vocal_horas || 4);
  const [antecedentesSalud, setAntecedentesSalud] = useState(
    clinical.data.anamnesis.antecedentes_salud || ''
  );
  const [autopercepcionVoz, setAutopercepcionVoz] = useState<number | null>(
    clinical.data.anamnesis.autopercepcion_voz ?? null
  );
  const [resumenClinico, setResumenClinico] = useState(clinical.data.anamnesis.resumen_clinico || '');

  // Symptoms & Risk Factors toggles
  const [sintomas, setSintomas] = useState<Record<string, boolean>>({
    carraspeo_frecuente: false,
    fatiga_vocal: false,
    dolor_al_hablar: false,
    sensacion_cuerpo_extrano: false,
    sequedad_laringea: false,
    perdida_de_agudos: false,
    disfonia_intermitente: false,
  });

  const [factoresRiesgo, setFactoresRiesgo] = useState<Record<string, boolean>>({
    tabaquismo: false,
    reflujo_laringofaringeo: false,
    consumo_alto_cafe_mate: false,
    ambiente_ruidoso_polvo: false,
    reposo_insuficiente: false,
    falta_hidratacion: false,
  });

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<any>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const animFrameRef = useRef<number>(0);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const f0SamplesRef = useRef<number[]>([]);
  const pitchTimerRef = useRef<any>(null);
  const [f0Stats, setF0Stats] = useState<{ mean: number; min: number; max: number; count: number } | null>(
    null
  );

  // YIN pitch detection (compacta, apta para muestreo conversacional)
  const yinDetect = (buffer: Float32Array, sampleRate: number): number | null => {
    const threshold = 0.15;
    const minLag = Math.floor(sampleRate / 500);
    const maxLag = Math.floor(sampleRate / 60);
    const half = Math.floor(buffer.length / 2);
    const yinBuffer = new Float32Array(half);
    for (let tau = 0; tau < half; tau++) {
      let sum = 0;
      for (let j = 0; j < half; j++) {
        const delta = buffer[j] - buffer[j + tau];
        sum += delta * delta;
      }
      yinBuffer[tau] = sum;
    }
    yinBuffer[0] = 1;
    let runningSum = 0;
    for (let tau = 1; tau < half; tau++) {
      runningSum += yinBuffer[tau];
      yinBuffer[tau] *= tau / runningSum;
    }
    let bestTau = -1;
    for (let tau = minLag; tau < Math.min(maxLag, half); tau++) {
      if (yinBuffer[tau] < threshold) {
        while (tau + 1 < half && yinBuffer[tau + 1] < yinBuffer[tau]) tau++;
        bestTau = tau;
        break;
      }
    }
    if (bestTau <= 0) return null;
    const freq = sampleRate / bestTau;
    return freq >= 60 && freq <= 600 ? freq : null;
  };

  const samplePitch = () => {
    const analyser = analyserRef.current;
    const audioCtx = audioCtxRef.current;
    if (!analyser || !audioCtx) return;
    try {
      const buf = new Float32Array(analyser.fftSize);
      analyser.getFloatTimeDomainData(buf);
      const f0 = yinDetect(buf, audioCtx.sampleRate);
      if (f0) {
        f0SamplesRef.current.push(f0);
        if (f0SamplesRef.current.length > 2000) f0SamplesRef.current.shift();
      }
    } catch {}
  };

  // Reset total al cambiar de paciente (evita ver datos del anterior)
  const resetFormulario = () => {
    setMotivoConsulta('');
    setDiagnosticoOrl('');
    setMetodoExploracion('Nasal');
    setResumenClinico('');
    setAntecedentesSalud('');
    setAutopercepcionVoz(null);
    setTranscripcion('');
    setAudioBlob(null);
    setF0Stats(null);
    setError('');
    setSintomas({
      carraspeo_frecuente: false,
      fatiga_vocal: false,
      dolor_al_hablar: false,
      sensacion_cuerpo_extrano: false,
      sequedad_laringea: false,
      perdida_de_agudos: false,
      disfonia_intermitente: false,
    });
    setFactoresRiesgo({
      tabaquismo: false,
      reflujo_laringofaringeo: false,
      consumo_alto_cafe_mate: false,
      ambiente_ruidoso_polvo: false,
      reposo_insuficiente: false,
      falta_hidratacion: false,
    });
  };

  useEffect(() => {
    resetFormulario();
    aplicadaRef.current = -1;
    baseRef.current = null;
    capturarBaseRef.current = false;
    setRecuperado(null);
    setSinSubir(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pacienteId]);

  // Hidrata el formulario una vez por hidratación del contexto
  const aplicadaRef = useRef(-1);
  useEffect(() => {
    if (clinical.cargaToken === aplicadaRef.current) return;
    if (pacienteId && clinical.data.paciente?.id !== pacienteId) return;
    aplicadaRef.current = clinical.cargaToken;
    const a = clinical.data.anamnesis || {};
    setMotivoConsulta(a.motivo_consulta || '');
    setDiagnosticoOrl(a.diagnostico_orl || '');
    if (a.metodo_exploracion) setMetodoExploracion(a.metodo_exploracion);
    setResumenClinico(a.resumen_clinico || '');
    setAntecedentesSalud(a.antecedentes_salud || '');
    setAutopercepcionVoz(a.autopercepcion_voz ?? null);
    setTranscripcion(a.transcripcion || '');
    if (a.sintomas) setSintomas(prev => ({ ...prev, ...a.sintomas }));
    if (a.factores_riesgo) setFactoresRiesgo(prev => ({ ...prev, ...a.factores_riesgo }));
    if (clinical.data.paciente?.demanda_vocal_horas) {
      setDemandaVocalHoras(clinical.data.paciente.demanda_vocal_horas);
    }
    // En el próximo render (ya con lo del servidor) se toma como base y se
    // busca un borrador local que no haya llegado a guardarse.
    capturarBaseRef.current = true;
    setHidratado(h => h + 1);
  }, [clinical.cargaToken]);

  // ── Borrador local: lo escrito queda en este navegador al instante ──
  const [hidratado, setHidratado] = useState(0);
  const [recuperado, setRecuperado] = useState<number | null>(null);
  const [sinSubir, setSinSubir] = useState(false);
  const baseRef = useRef<string | null>(null); // lo último que tiene el servidor
  const capturarBaseRef = useRef(false);
  const hidratadoVistoRef = useRef(0);
  const camposRef = useRef<Record<string, unknown>>({});
  camposRef.current = {
    motivo_consulta: motivoConsulta,
    diagnostico_orl: diagnosticoOrl,
    metodo_exploracion: metodoExploracion,
    demanda_vocal_horas: demandaVocalHoras,
    antecedentes_salud: antecedentesSalud,
    autopercepcion_voz: autopercepcionVoz,
    resumen_clinico: resumenClinico,
    transcripcion,
    sintomas,
    factores_riesgo: factoresRiesgo,
  };
  const pacienteIdRef = useRef(pacienteId);
  pacienteIdRef.current = pacienteId;
  const saveStateRef = useRef(saveState);
  saveStateRef.current = saveState;
  const guardarRef = useRef<(o?: any) => void>(() => {});

  const aplicarCampos = (d: Record<string, any>) => {
    if (typeof d.motivo_consulta === 'string') setMotivoConsulta(d.motivo_consulta);
    if (typeof d.diagnostico_orl === 'string') setDiagnosticoOrl(d.diagnostico_orl);
    if (typeof d.metodo_exploracion === 'string') setMetodoExploracion(d.metodo_exploracion);
    if (typeof d.demanda_vocal_horas === 'number') setDemandaVocalHoras(d.demanda_vocal_horas);
    if (typeof d.antecedentes_salud === 'string') setAntecedentesSalud(d.antecedentes_salud);
    if (d.autopercepcion_voz === null || typeof d.autopercepcion_voz === 'number') setAutopercepcionVoz(d.autopercepcion_voz);
    if (typeof d.resumen_clinico === 'string') setResumenClinico(d.resumen_clinico);
    if (typeof d.transcripcion === 'string') setTranscripcion(d.transcripcion);
    if (d.sintomas && typeof d.sintomas === 'object') setSintomas(prev => ({ ...prev, ...d.sintomas }));
    if (d.factores_riesgo && typeof d.factores_riesgo === 'object') setFactoresRiesgo(prev => ({ ...prev, ...d.factores_riesgo }));
  };

  useEffect(() => {
    if (!pacienteId) return;
    const actual = jsonEstable(camposRef.current);
    // La base se toma en el render que ya muestra lo que vino del servidor
    // (cuando cambia «hidratado»), no en el mismo render en que se pidió.
    const recienHidratado = hidratado !== hidratadoVistoRef.current;
    hidratadoVistoRef.current = hidratado;
    if (capturarBaseRef.current && recienHidratado) {
      capturarBaseRef.current = false;
      baseRef.current = actual;
      const b = leerBorrador(pacienteId);
      if (b && jsonEstable(b.datos) !== actual) {
        aplicarCampos(b.datos as Record<string, any>);
        setRecuperado(b.guardadoEn);
        setSinSubir(true);
      } else if (b) {
        borrarBorrador(pacienteId);
      }
      return;
    }
    if (baseRef.current === null || capturarBaseRef.current) return;
    if (actual === baseRef.current) {
      borrarBorrador(pacienteId);
      setSinSubir(false);
    } else {
      guardarBorrador(pacienteId, camposRef.current);
      setSinSubir(true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hidratado, pacienteId, motivoConsulta, diagnosticoOrl, metodoExploracion, demandaVocalHoras,
      antecedentesSalud, autopercepcionVoz, resumenClinico, transcripcion, sintomas, factoresRiesgo]);

  // Si el guardado falló por falta de internet, reintenta solo cuando vuelve.
  useEffect(() => {
    const alVolver = () => {
      const pid = pacienteIdRef.current;
      if (pid && saveStateRef.current === 'error' && leerBorrador(pid)) guardarRef.current();
    };
    window.addEventListener('online', alVolver);
    return () => window.removeEventListener('online', alVolver);
  }, []);

  const descartarRecuperado = () => {
    if (!pacienteId) return;
    borrarBorrador(pacienteId);
    if (baseRef.current) {
      try { aplicarCampos(JSON.parse(baseRef.current)); } catch {}
    }
    setRecuperado(null);
    setSinSubir(false);
  };

  // Audio recording timer
  useEffect(() => {
    if (recording && !paused) {
      timerRef.current = setInterval(() => {
        setSeconds(s => s + 1);
      }, 1000);
    } else {
      clearInterval(timerRef.current);
    }
    return () => clearInterval(timerRef.current);
  }, [recording, paused]);

  // Passive visualizer draw loop
  const drawVisualizer = () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    if (recording && analyserRef.current) {
      const bufferLength = analyserRef.current.frequencyBinCount;
      const dataArray = new Uint8Array(bufferLength);
      analyserRef.current.getByteFrequencyData(dataArray);

      const barWidth = (w / 32);
      let x = 0;
      for (let i = 0; i < 32; i++) {
        const barHeight = (dataArray[i * 4] / 255) * h * 0.85;
        const gradient = ctx.createLinearGradient(0, h, 0, 0);
        gradient.addColorStop(0, '#6366f1');
        gradient.addColorStop(1, '#10b981');
        ctx.fillStyle = gradient;
        ctx.fillRect(x, h - barHeight, barWidth - 2, barHeight);
        x += barWidth;
      }
    } else {
      // Idle wave
      ctx.strokeStyle = '#334155';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(0, h / 2);
      for (let x = 0; x < w; x += 5) {
        const y = h / 2 + Math.sin(x * 0.05 + Date.now() * 0.003) * 3;
        ctx.lineTo(x, y);
      }
      ctx.stroke();
    }

    animFrameRef.current = requestAnimationFrame(drawVisualizer);
  };

  useEffect(() => {
    animFrameRef.current = requestAnimationFrame(drawVisualizer);
    return () => cancelAnimationFrame(animFrameRef.current);
  }, [recording]);

  const startRecording = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });

      // AudioContext setup for visualizer + live F0 tracking
      const audioCtx = new AudioContext();
      const source = audioCtx.createMediaStreamSource(stream);
      const analyser = audioCtx.createAnalyser();
      analyser.fftSize = 2048;
      source.connect(analyser);
      audioCtxRef.current = audioCtx;
      analyserRef.current = analyser;
      f0SamplesRef.current = [];
      setF0Stats(null);
      pitchTimerRef.current = setInterval(samplePitch, 120);

      const mr = new MediaRecorder(stream, { mimeType: 'audio/webm;codecs=opus' });
      chunksRef.current = [];
      mr.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      mr.onstop = () => {
        const blob = new Blob(chunksRef.current, { type: 'audio/webm' });
        setAudioBlob(blob);
        stream.getTracks().forEach(t => t.stop());
        audioCtxRef.current?.close();
      };

      mr.start();
      mediaRecorderRef.current = mr;
      setRecording(true);
      setPaused(false);
      setSeconds(0);
      setError('');
    } catch (e) {
      setError('No se pudo acceder al micrófono para la sesión de audio.');
    }
  };

  const pauseRecording = () => {
    if (!mediaRecorderRef.current) return;
    if (paused) {
      mediaRecorderRef.current.resume();
      setPaused(false);
      if (!pitchTimerRef.current) pitchTimerRef.current = setInterval(samplePitch, 120);
    } else {
      mediaRecorderRef.current.pause();
      setPaused(true);
      if (pitchTimerRef.current) {
        clearInterval(pitchTimerRef.current);
        pitchTimerRef.current = null;
      }
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== 'inactive') {
      mediaRecorderRef.current.stop();
    }
    if (pitchTimerRef.current) {
      clearInterval(pitchTimerRef.current);
      pitchTimerRef.current = null;
    }
    // Consolidar F0 conversacional de la propia voz del paciente
    const samples = f0SamplesRef.current.filter(f => f >= 60 && f <= 600);
    if (samples.length >= 5) {
      const sorted = [...samples].sort((a, b) => a - b);
      const mean = sorted.reduce((a, b) => a + b, 0) / sorted.length;
      const stats = {
        mean: Math.round(mean * 10) / 10,
        min: Math.round(sorted[0] * 10) / 10,
        max: Math.round(sorted[sorted.length - 1] * 10) / 10,
        count: sorted.length,
      };
      setF0Stats(stats);
      clinical.setAcustica({
        ...clinical.data.acustica,
        f0_mean: stats.mean,
        f0_min: stats.min,
        f0_max: stats.max,
      });
    }
    setRecording(false);
    setPaused(false);
  };

  const formatTime = (totalSec: number) => {
    const mins = Math.floor(totalSec / 60);
    const secs = totalSec % 60;
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  };

  const transcribirAudio = async () => {
    if (!audioBlob) return;
    setTranscribing(true);
    setError('');
    try {
      const fd = new FormData();
      fd.append('audio', audioBlob, 'anamnesis_sesion.webm');
      const r = await fetch(`${BACKEND_URL}/api/anamnesis/transcribir`, { method: 'POST', body: fd });
      const data = await r.json();
      if (data.error) { setError(data.error); return; }
      setTranscripcion(data.transcripcion || '');
    } catch {
      setError('Error conectando con el servidor de transcripción Whisper.');
    }
    setTranscribing(false);
  };

  const estructurarConIA = async () => {
    if (!transcripcion) return;
    setStructuring(true);
    setError('');
    try {
      const fd = new FormData();
      fd.append('transcripcion', transcripcion);
      const r = await fetch(`${BACKEND_URL}/api/anamnesis/estructurar`, { method: 'POST', body: fd });
      const data = await r.json();
      if (data.error) { setError(data.error); return; }

      if (data.motivo_consulta) setMotivoConsulta(data.motivo_consulta);
      if (data.diagnostico_orl) setDiagnosticoOrl(data.diagnostico_orl);
      if (data.metodo_exploracion) setMetodoExploracion(data.metodo_exploracion);
      if (data.resumen_clinico) setResumenClinico(data.resumen_clinico);

      if (data.sintomas) {
        setSintomas(prev => ({ ...prev, ...data.sintomas }));
      }
      if (data.factores_riesgo) {
        setFactoresRiesgo(prev => ({ ...prev, ...data.factores_riesgo }));
      }

      // Auto-complete: ocupación, demanda vocal, comorbilidades y edad estimada
      const extraPaciente: any = {};
      if (data.ocupacion) extraPaciente.ocupacion = data.ocupacion;
      if (data.demanda_vocal_horas != null && !isNaN(Number(data.demanda_vocal_horas))) {
        const dvh = Number(data.demanda_vocal_horas);
        setDemandaVocalHoras(dvh);
        extraPaciente.demanda_vocal_horas = dvh;
      }
      if (data.edad_anos != null && !isNaN(Number(data.edad_anos)) && !clinical.data.paciente.fecha_nacimiento) {
        const birthYear = new Date().getFullYear() - Math.round(Number(data.edad_anos));
        extraPaciente.fecha_nacimiento = `${birthYear}-01-01`;
      }
      if (Object.keys(extraPaciente).length > 0) {
        clinical.setPaciente({ ...clinical.data.paciente, ...extraPaciente });
      }
      if (Array.isArray(data.comorbilidades) && data.comorbilidades.length > 0) {
        const nuevas = data.comorbilidades.filter((c: any) => c && String(c).trim());
        if (nuevas.length > 0) {
          setAntecedentesSalud(prev => {
            const base = prev ? prev.split('\n').map((l: string) => l.trim()).filter(Boolean) : [];
            const merged = [...base];
            nuevas.forEach((c: any) => {
              const t = String(c).trim();
              if (t && !merged.some(m => m.toLowerCase() === t.toLowerCase())) merged.push(t);
            });
            return merged.join('\n');
          });
        }
      }

      guardarContextoClinico(data);
    } catch {
      setError('Error al procesar la anamnesis.');
    }
    setStructuring(false);
  };

  const guardarContextoClinico = (overrideData?: any) => {
    const dvh = overrideData?.demanda_vocal_horas != null && !isNaN(Number(overrideData.demanda_vocal_horas))
      ? Number(overrideData.demanda_vocal_horas)
      : demandaVocalHoras;
    const ocup = overrideData?.ocupacion || clinical.data.paciente?.ocupacion || '';
    const anamnesisObj = {
      motivo_consulta: overrideData?.motivo_consulta || motivoConsulta,
      diagnostico_orl: overrideData?.diagnostico_orl || diagnosticoOrl,
      metodo_exploracion: overrideData?.metodo_exploracion || metodoExploracion,
      sintomas: overrideData?.sintomas || sintomas,
      factores_riesgo: overrideData?.factores_riesgo || factoresRiesgo,
      resumen_clinico: overrideData?.resumen_clinico || resumenClinico,
      antecedentes_salud: antecedentesSalud,
      autopercepcion_voz: autopercepcionVoz,
      transcripcion: transcripcion,
    };

    clinical.setAnamnesis(anamnesisObj);
    clinical.setPaciente({
      ...clinical.data.paciente,
      demanda_vocal_horas: dvh,
      ...(ocup ? { ocupacion: ocup } : {}),
    });
    clinical.markStep('anamnesis');

    // Persistir en backend con feedback (anamnesis + demanda/ocupación del paciente)
    if (pacienteId) {
      const pid = pacienteId;
      const enviado = jsonEstable({ ...anamnesisObj, demanda_vocal_horas: dvh });
      setSaveState('saving');
      (async () => {
        try {
          const fd = new FormData();
          fd.append('paciente_id', pacienteId);
          fd.append('motivo_consulta', anamnesisObj.motivo_consulta || '');
          fd.append('diagnostico_orl', anamnesisObj.diagnostico_orl || '');
          fd.append('metodo_exploracion', anamnesisObj.metodo_exploracion || '');
          fd.append('sintomas', JSON.stringify(anamnesisObj.sintomas || {}));
          fd.append('factores_riesgo', JSON.stringify(anamnesisObj.factores_riesgo || {}));
          fd.append('resumen_clinico', anamnesisObj.resumen_clinico || '');
          fd.append('transcripcion_audio', anamnesisObj.transcripcion || '');
          fd.append('antecedentes_salud', anamnesisObj.antecedentes_salud || '');
          if (anamnesisObj.autopercepcion_voz != null) {
            fd.append('autopercepcion_voz', String(anamnesisObj.autopercepcion_voz));
          }
          const r1 = await fetch(`${BACKEND_URL}/api/anamnesis`, { method: 'POST', body: fd });
          if (!r1.ok) {
            const err = await r1.json().catch(() => ({}));
            throw new Error(err.detail || `Anamnesis: error ${r1.status}`);
          }
          // Verificación de persistencia: si el backend es viejo o falta la
          // migración, la autopercepción se pierde en silencio. Avisarlo.
          if (anamnesisObj.autopercepcion_voz != null) {
            try {
              const rv = await fetch(`${BACKEND_URL}/api/anamnesis?paciente_id=${pacienteId}`);
              if (rv.ok) {
                const got = await rv.json();
                if (got && got.autopercepcion_voz == null) {
                  setError('Anamnesis guardada, pero el servidor NO persistió la autopercepción: redeployá el backend (Render) con el último commit y corré supabase/anamnesis_autopercepcion.sql');
                }
              }
            } catch {}
          }
          const fp = new FormData();
          if (dvh != null) fp.append('demanda_vocal_horas', String(dvh));
          if (ocup) fp.append('ocupacion', ocup);
          if ([...fp.keys()].length > 0) {
            const r2 = await fetch(`${BACKEND_URL}/api/pacientes/${pacienteId}`, {
              method: 'PUT', body: fp,
            });
            if (!r2.ok) {
              const err = await r2.json().catch(() => ({}));
              throw new Error(err.detail || `Paciente: error ${r2.status}`);
            }
          }
          // El servidor ya lo tiene: el borrador local se borra, salvo que se
          // haya seguido escribiendo mientras se guardaba.
          const b = leerBorrador(pid);
          if (!b || jsonEstable(b.datos) === enviado) borrarBorrador(pid);
          if (pacienteIdRef.current === pid) {
            baseRef.current = enviado;
            setRecuperado(null);
            setSinSubir(jsonEstable(camposRef.current) !== enviado);
          }
          setSaveState('saved');
          setTimeout(() => setSaveState(prev => prev === 'saved' ? 'idle' : prev), 3500);
        } catch (e: any) {
          setSaveState('error');
          setError(e.message || 'No se pudo guardar la anamnesis');
        }
      })();
    }
  };
  guardarRef.current = guardarContextoClinico;

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      {recuperado !== null && (
        <div className="bg-amber-50 dark:bg-amber-500/10 border border-amber-300 dark:border-amber-500/30 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-amber-900 dark:text-amber-200">
            Recuperé lo que habías escrito en esta anamnesis ({haceCuanto(recuperado)}) y que no había llegado a guardarse. Revisalo y guardalo.
          </p>
          <div className="flex gap-2">
            <button
              onClick={() => guardarContextoClinico()}
              disabled={saveState === 'saving'}
              className="px-3 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-500 text-white text-xs font-bold disabled:opacity-60"
            >
              Guardar ahora
            </button>
            <button
              onClick={descartarRecuperado}
              className="px-3 py-1.5 rounded-xl border border-amber-400 text-amber-800 dark:text-amber-200 text-xs font-bold"
            >
              Descartar lo recuperado
            </button>
          </div>
        </div>
      )}

      {/* 1. BARRA SUPERIOR DE SESIÓN CLÍNICA (Discreta y Profesional) */}
      <div className="bg-white dark:bg-[#111827] border border-gray-200 dark:border-white/10 rounded-2xl p-4 shadow-sm flex flex-wrap items-center justify-between gap-4 transition-colors">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-indigo-500/10 text-indigo-600 dark:text-indigo-400 flex items-center justify-center font-bold">
            <Stethoscope size={18} />
          </div>
          <div>
            <h2 className="text-sm font-bold text-gray-900 dark:text-white flex items-center gap-2">
              Entrevista Clínica Fonoaudiológica
              {clinical.data.paciente.nombre_completo && (
                <span className="text-xs font-semibold text-indigo-600 dark:text-indigo-400 bg-indigo-50 dark:bg-indigo-950/50 px-2 py-0.5 rounded-full border border-indigo-200 dark:border-indigo-800/40">
                  {clinical.data.paciente.nombre_completo}
                </span>
              )}
            </h2>
            <p className="text-[11px] text-gray-500 dark:text-gray-400">
              Captura discreta de audio + campos clínicos guiados
            </p>
          </div>
        </div>

        {/* Discreet Pill Audio Control Bar */}
        <div className="flex items-center gap-2 bg-gray-50 dark:bg-white/5 border border-gray-200 dark:border-white/10 p-1.5 rounded-full">
          {!recording ? (
            <button
              onClick={startRecording}
              className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold transition-all shadow-sm active:scale-95"
            >
              <Mic size={14} />
              <span>Sesión de Audio</span>
            </button>
          ) : (
            <div className="flex items-center gap-1.5 px-2">
              {/* LED Pulsante Verde */}
              <span className="relative flex h-2.5 w-2.5">
                <span className={`animate-ping absolute inline-flex h-full w-full rounded-full ${paused ? 'bg-amber-400' : 'bg-emerald-400'} opacity-75`} />
                <span className={`relative inline-flex rounded-full h-2.5 w-2.5 ${paused ? 'bg-amber-500' : 'bg-emerald-500'}`} />
              </span>
              <span className="font-mono text-xs font-bold text-gray-800 dark:text-white px-1">
                {formatTime(seconds)}
              </span>
              <button
                onClick={pauseRecording}
                className="p-1 rounded-full hover:bg-gray-200 dark:hover:bg-white/10 text-gray-700 dark:text-gray-300"
                title={paused ? 'Reanudar' : 'Pausar'}
              >
                {paused ? <Play size={13} /> : <Pause size={13} />}
              </button>
              <button
                onClick={stopRecording}
                className="p-1 rounded-full bg-red-500/20 text-red-600 dark:text-red-400 hover:bg-red-500/30 ml-1"
                title="Detener"
              >
                <Square size={13} />
              </button>
            </div>
          )}

          {audioBlob && !recording && (
            <div className="flex items-center gap-2 pl-2 border-l border-gray-200 dark:border-white/10">
              <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-bold flex items-center gap-1">
                <CheckCircle2 size={12} /> Audio Listo
              </span>
              <button
                onClick={transcribirAudio}
                disabled={transcribing}
                className="px-2.5 py-1 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white text-[11px] font-bold flex items-center gap-1 disabled:opacity-50"
              >
                {transcribing ? <Loader2 size={12} className="animate-spin" /> : <FileText size={12} />}
                Transcribir
              </button>
            </div>
          )}
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-600 dark:text-red-400 flex items-center gap-2">
          <AlertCircle size={15} className="shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* 1b. INFORME ORL (OCR) — antes de los campos, vuelca a Diagnóstico ORL */}
      <InformeOrlUpload
        pacienteId={pacienteId}
        onVolcado={({ diagnostico, metodo, texto }) => {
          if (diagnostico) setDiagnosticoOrl(diagnostico);
          if (metodo) setMetodoExploracion(metodo);
          const bloque = `[Informe ORL]\n${texto}`.trim();
          const nuevoResumen = resumenClinico
            ? `${resumenClinico}\n\n${bloque}`
            : bloque;
          setResumenClinico(nuevoResumen);
          guardarContextoClinico({
            diagnostico_orl: diagnostico || diagnosticoOrl,
            metodo_exploracion: metodo || metodoExploracion,
            resumen_clinico: nuevoResumen,
          });
        }}
      />

      {/* 2. CAMPOS CLÍNICOS GUIADOS PRINCIPALES */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Columna Izquierda & Centro: Formulario Anamnesis */}
        <div className="lg:col-span-2 space-y-5">
          {/* Motivo de Consulta & ORL */}
          <div className="bg-white dark:bg-[#111827] rounded-2xl border border-gray-200 dark:border-white/10 p-5 shadow-sm space-y-4">
            <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2 border-b border-gray-100 dark:border-white/5 pb-2">
              <Activity size={16} className="text-indigo-500" />
              Sintomatología Motivo de Consulta & Diagnóstico ORL
            </h3>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-semibold text-gray-600 dark:text-gray-300 mb-1">
                  Motivo de Consulta Principal
                </label>
                <textarea
                  value={motivoConsulta}
                  onChange={e => setMotivoConsulta(e.target.value)}
                  onBlur={() => guardarContextoClinico()}
                  rows={3}
                  placeholder="Ej: Ronquera progresiva hace 3 meses, fatiga al final de la jornada docente..."
                  className="w-full px-3 py-2 bg-gray-50 dark:bg-[#0b0f19] border border-gray-300 dark:border-gray-700 rounded-xl text-xs text-gray-900 dark:text-gray-100 focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold text-gray-600 dark:text-gray-300 mb-1">
                  Informe Laringoscópico / Diagnóstico ORL
                </label>
                <textarea
                  value={diagnosticoOrl}
                  onChange={e => setDiagnosticoOrl(e.target.value)}
                  onBlur={() => guardarContextoClinico()}
                  rows={3}
                  placeholder="Ej: Esbozo nodular bilateral en tercio anterior e medio cordal, hiato longitudinal..."
                  className="w-full px-3 py-2 bg-gray-50 dark:bg-[#0b0f19] border border-gray-300 dark:border-gray-700 rounded-xl text-xs text-gray-900 dark:text-gray-100 focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2">
              <div>
                <label className="block text-xs font-semibold text-gray-600 dark:text-gray-300 mb-1">
                  Método de Exploración ORL
                </label>
                <select
                  value={metodoExploracion}
                  onChange={e => { setMetodoExploracion(e.target.value); guardarContextoClinico(); }}
                  className="w-full px-3 py-2 bg-gray-50 dark:bg-[#0b0f19] border border-gray-300 dark:border-gray-700 rounded-xl text-xs text-gray-900 dark:text-gray-100 focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                >
                  <option className="bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100">Nasoangiofibroscopía Rígida/Flexible</option>
                  <option className="bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100">Laringostroboscopía de Alta Resolución</option>
                  <option className="bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100">Telelaringoscopía Rígida (70°)</option>
                  <option className="bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100">Sin informe ORL previo</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-gray-600 dark:text-gray-300 mb-1">
                  Demanda Vocal Estimada (Horas/Día)
                </label>
                <input
                  type="number"
                  min={1}
                  max={16}
                  value={demandaVocalHoras}
                  onChange={e => { setDemandaVocalHoras(Number(e.target.value)); guardarContextoClinico(); }}
                  className="w-full px-3 py-2 bg-gray-50 dark:bg-[#0b0f19] border border-gray-300 dark:border-gray-700 rounded-xl text-xs text-gray-900 dark:text-gray-100 focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-gray-600 dark:text-gray-300 mb-1">
                Antecedentes de Salud y Comorbilidades
              </label>
              <textarea
                value={antecedentesSalud}
                onChange={e => setAntecedentesSalud(e.target.value)}
                onBlur={() => guardarContextoClinico()}
                rows={2}
                placeholder="Ej: hipotiroidismo, RGE, alergias estacionales, asma... (se autocompletan desde la entrevista)"
                className="w-full px-3 py-2 bg-gray-50 dark:bg-[#0b0f19] border border-gray-300 dark:border-gray-700 rounded-xl text-xs text-gray-900 dark:text-gray-100 focus:ring-2 focus:ring-indigo-500 focus:outline-none"
              />
            </div>

            <div className="p-3 rounded-xl bg-indigo-500/5 border border-indigo-500/20">
              <div className="flex items-center justify-between mb-1">
                <label className="block text-xs font-bold text-gray-700 dark:text-gray-200">
                  Autopercepción: ¿qué puntaje del 0 al 10 le darías a tu calidad de voz actualmente?
                </label>
                <span className="text-lg font-black text-indigo-600 dark:text-indigo-400 min-w-[2.5rem] text-center">
                  {autopercepcionVoz != null ? autopercepcionVoz : '—'}
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={10}
                step={1}
                value={autopercepcionVoz ?? 5}
                onChange={e => { setAutopercepcionVoz(Number(e.target.value)); }}
                onMouseUp={() => guardarContextoClinico()}
                onTouchEnd={() => guardarContextoClinico()}
                className="w-full accent-indigo-600"
              />
              <div className="flex justify-between text-[10px] text-gray-400 font-semibold">
                <span>0 = Sin voz / muy mala</span>
                <span>10 = Voz óptima</span>
              </div>
              <p className="text-[10px] text-gray-400 mt-1">
                Valor basal para comparar en la reevaluación de la sesión 8 (pronóstico terapéutico).
              </p>
            </div>
          </div>

          {/* Síntomas Vocales Específicos */}
          <div className="bg-white dark:bg-[#111827] rounded-2xl border border-gray-200 dark:border-white/10 p-5 shadow-sm space-y-3">
            <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2 border-b border-gray-100 dark:border-white/5 pb-2">
              <Volume2 size={16} className="text-amber-500" />
              Síntomas Vocales y Sensaciones Laringofaríngeas
            </h3>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
              {[
                { id: 'carraspeo_frecuente', label: 'Carraspeo frecuente' },
                { id: 'fatiga_vocal', label: 'Fatiga vocal vespertina' },
                { id: 'dolor_al_hablar', label: 'Dolor / Tensión cervical' },
                { id: 'sensacion_cuerpo_extrano', label: 'Sensación de cuerpo extraño' },
                { id: 'sequedad_laringea', label: 'Sequedad de mucosas' },
                { id: 'perdida_de_agudos', label: 'Pérdida de rango agudo' },
                { id: 'disfonia_intermitente', label: 'Disfonía intermitente' },
              ].map(item => (
                <label
                  key={item.id}
                  className={`flex items-center gap-2 p-2 rounded-xl border text-xs font-semibold cursor-pointer transition-all ${
                    sintomas[item.id]
                      ? 'bg-amber-500/10 border-amber-500/40 text-amber-700 dark:text-amber-300'
                      : 'bg-gray-50 dark:bg-white/5 border-gray-200 dark:border-white/5 text-gray-600 dark:text-gray-400'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={Boolean(sintomas[item.id])}
                    onChange={e => {
                      const next = { ...sintomas, [item.id]: e.target.checked };
                      setSintomas(next);
                      guardarContextoClinico({ sintomas: next });
                    }}
                    className="rounded text-amber-600 focus:ring-amber-500 shrink-0"
                  />
                  <span>{item.label}</span>
                </label>
              ))}
            </div>
          </div>

          {/* Factores de Riesgo */}
          <div className="bg-white dark:bg-[#111827] rounded-2xl border border-gray-200 dark:border-white/10 p-5 shadow-sm space-y-3">
            <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2 border-b border-gray-100 dark:border-white/5 pb-2">
              <AlertCircle size={16} className="text-purple-500" />
              Factores de Riesgo e Higiene Vocal
            </h3>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-2">
              {[
                { id: 'tabaquismo', label: 'Tabaquismo activo/pasivo' },
                { id: 'reflujo_laringofaringeo', label: 'Reflujo Laringofaríngeo (RLF)' },
                { id: 'consumo_alto_cafe_mate', label: 'Alto consumo café/mate' },
                { id: 'ambiente_ruidoso_polvo', label: 'Ambiente ruidoso o polvo' },
                { id: 'reposo_insuficiente', label: 'Reposo nocturno < 6h' },
                { id: 'falta_hidratacion', label: 'Hidratación < 1.5L/día' },
              ].map(item => (
                <label
                  key={item.id}
                  className={`flex items-center gap-2 p-2 rounded-xl border text-xs font-semibold cursor-pointer transition-all ${
                    factoresRiesgo[item.id]
                      ? 'bg-purple-500/10 border-purple-500/40 text-purple-700 dark:text-purple-300'
                      : 'bg-gray-50 dark:bg-white/5 border-gray-200 dark:border-white/5 text-gray-600 dark:text-gray-400'
                  }`}
                >
                  <input
                    type="checkbox"
                    checked={Boolean(factoresRiesgo[item.id])}
                    onChange={e => {
                      const next = { ...factoresRiesgo, [item.id]: e.target.checked };
                      setFactoresRiesgo(next);
                      guardarContextoClinico({ factores_riesgo: next });
                    }}
                    className="rounded text-purple-600 focus:ring-purple-500 shrink-0"
                  />
                  <span>{item.label}</span>
                </label>
              ))}
            </div>
          </div>
        </div>

        {/* Columna Derecha: Transcripción, Estructuración IA & Visor Pasivo de Audio */}
        <div className="space-y-5">
          {/* Visor de Audio Pasivo Discreto */}
          <div className="bg-white dark:bg-[#111827] rounded-2xl border border-gray-200 dark:border-white/10 p-4 shadow-sm">
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-bold text-gray-700 dark:text-gray-300 flex items-center gap-1.5">
                <Activity size={14} className="text-emerald-500" />
                Monitor de Señal de Audio
              </span>
              <span className="text-[10px] text-gray-400 font-mono">
                {recording ? (paused ? 'Pausado' : 'Grabando') : audioBlob ? 'Audio Cargado' : 'En Espera'}
              </span>
            </div>

            {/* Canvas Visualizador Discreto */}
            <div className="bg-slate-900 rounded-xl p-2 border border-slate-800 h-20 flex items-center justify-center overflow-hidden">
              <canvas ref={canvasRef} width={300} height={60} className="w-full h-full" />
            </div>

            {/* F0 del monitor: mide TODO lo que entra al micrófono (tu voz y la
                del paciente), así que es solo orientativa y no se guarda. La F0
                del paciente se mide abajo, con PitchMeter, y queda en su historia. */}
            {f0Stats && (
              <div className="mt-2 p-2 rounded-xl bg-gray-500/10 border border-gray-500/30 flex items-center justify-between">
                <span className="text-[11px] font-bold text-gray-700 dark:text-gray-300">
                  F0 de la entrevista (ambas voces, orientativa): {f0Stats.mean} Hz
                </span>
                <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-mono">
                  mín {f0Stats.min} · máx {f0Stats.max} · n={f0Stats.count}
                </span>
              </div>
            )}
            {recording && (
              <p className="mt-1.5 text-[10px] text-gray-400">
                Midiendo F0 de la entrevista (incluye tu voz). Para la F0 del paciente usá PitchMeter, abajo.
              </p>
            )}

            {audioBlob && (
              <div className="mt-3 pt-2 border-t border-gray-100 dark:border-white/5 flex items-center justify-between text-xs">
                <audio
                  src={URL.createObjectURL(audioBlob)}
                  controls
                  className="w-full h-8 rounded-lg text-xs"
                />
              </div>
            )}
          </div>

          {/* Transcripción Whisper */}
          <div className="bg-white dark:bg-[#111827] rounded-2xl border border-gray-200 dark:border-white/10 p-4 shadow-sm space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-gray-800 dark:text-white flex items-center gap-1.5">
                <FileText size={14} className="text-indigo-500" />
                Transcripción de Voz
              </span>
              {transcripcion && (
                <button
                  onClick={estructurarConIA}
                  disabled={structuring}
                  className="px-3 py-1 rounded-full bg-purple-600 hover:bg-purple-500 text-white text-[11px] font-bold flex items-center gap-1 shadow-sm disabled:opacity-50"
                >
                  {structuring ? <Loader2 size={12} className="animate-spin" /> : <Sparkles size={12} />}
                  Sintetizar
                </button>
              )}
            </div>

            <textarea
              value={transcripcion}
              onChange={e => setTranscripcion(e.target.value)}
              onBlur={() => guardarContextoClinico()}
              rows={6}
              placeholder="La transcripción del audio de la consulta se generará aquí..."
              className="w-full px-3 py-2 bg-gray-50 dark:bg-[#0b0f19] border border-gray-200 dark:border-gray-800 rounded-xl text-xs text-gray-800 dark:text-gray-200 focus:outline-none"
            />
          </div>

          {/* Resumen Sintético */}
          <div className="bg-white dark:bg-[#111827] rounded-2xl border border-gray-200 dark:border-white/10 p-4 shadow-sm space-y-2">
            <span className="text-xs font-bold text-gray-800 dark:text-white block">
              Sintesis Clínica de Anamnesis
            </span>
            <textarea
              value={resumenClinico}
              onChange={e => setResumenClinico(e.target.value)}
              onBlur={() => guardarContextoClinico()}
              rows={4}
              placeholder="Resumen del cuadro para incluir en el reporte final..."
              className="w-full px-3 py-2 bg-gray-50 dark:bg-[#0b0f19] border border-gray-200 dark:border-gray-800 rounded-xl text-xs text-gray-800 dark:text-gray-200 focus:outline-none"
            />
            <button
              onClick={() => guardarContextoClinico()}
              disabled={saveState === 'saving'}
              className="w-full py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-bold text-xs flex items-center justify-center gap-1.5 shadow-md shadow-indigo-600/20 disabled:opacity-60"
            >
              {saveState === 'saving'
                ? <><Loader2 size={14} className="animate-spin" /> Guardando…</>
                : saveState === 'saved'
                  ? <><CheckCircle2 size={14} /> Guardado en historia clínica</>
                  : <><Save size={14} /> Guardar Anamnesis en Historia Clínica</>}
            </button>
            {saveState === 'error' && (
              <p className="text-[11px] text-red-600 dark:text-red-400 font-semibold">
                No se pudo guardar en el servidor. Lo escrito queda guardado en este navegador y se vuelve a intentar solo cuando vuelve internet.
              </p>
            )}
            {saveState !== 'error' && saveState !== 'saving' && sinSubir && (
              <p className="text-[11px] text-amber-700 dark:text-amber-300 font-semibold">
                Guardado en este navegador. Falta guardarlo en la historia clínica.
              </p>
            )}
          </div>
        </div>
      </div>

      {/* F0 conversacional del paciente: parte de la evaluación inicial. Se
          guarda en la historia (misma serie que el Companion y "Voz y sesiones"). */}
      <details className="bg-white/80 dark:bg-white/5 rounded-2xl border border-gray-200 dark:border-white/10 p-4 shadow-sm" open>
        <summary className="cursor-pointer text-sm font-bold text-gray-900 dark:text-white">
          F0 conversacional del paciente (PitchMeter)
          <span className="ml-2 text-xs font-normal text-gray-500 dark:text-gray-400">
            Pedile que hable solo unos 30–60 s (por ejemplo, que cuente qué hizo hoy). Al detener se guarda en su historia.
          </span>
        </summary>
        <div className="mt-4">
          <PitchMeterModule contexto="anamnesis" />
        </div>
      </details>
    </div>
  );
}
