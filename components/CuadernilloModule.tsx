import React, { useState, useEffect } from 'react';
import { FileText, Download, Loader2, CheckCircle2, Settings, Sparkles, AlertCircle, Shield, Music, Activity, Wind, MessageCircle, Mail, X, Send, Zap, Image as ImageIcon, Upload, Trash2 } from 'lucide-react';
import { useClinical } from './ClinicalContext';
import { useAuth } from './AuthContext';
import { firmaProfesional } from './clinicalUtils';
import { centroPorId } from './centros';
import { hoyAR } from '../utils/fechas';

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

interface Props {
  pacienteId: string | null;
  initialExerciseIds?: string[];
  /** Abre «Práctica en casa» con el origen indicado (fonoar, cuadernillo, tvso). */
  onArmarPractica?: (origen: string) => void;
}

interface Exercise {
  id: string;
  name: string;
  description: string;
  steps: string[];
  duration_min?: number;
  phrases?: string[];
}

interface Section {
  id: string;
  name: string;
  description: string;
  exercises: Exercise[];
}

interface Preset {
  id: string;
  name: string;
  description: string;
  exercise_ids: string[];
  sesiones_recomendadas: number;
  frecuencia: string;
  categoria?: string;
}

const CATEGORIA_LABELS: Record<string, string> = {
  funcionales: 'Patologías funcionales',
  organicas: 'Patologías orgánicas',
  congenitas: 'Patologías congénitas',
  minimas_estructurales: 'Alteraciones mínimas estructurales',
  mantenimiento: 'Mantenimiento y prevención',
};

const DEFAULT_PRESETS: Preset[] = [
  {
    id: "dmt_1",
    name: "DMT Tipo I — Hiperfunción Isométrica",
    description: "Isometría laríngea con laringe elevada y tensión. Foco en Le Huche, descontracturación cervical y descenso laríngeo.",
    exercise_ids: ["le_huche", "shiatsu_cabeza", "rotacion_hombros", "masaje_laringeo", "descenso_laringeo", "respiracion_abdominal", "laxvox_agua", "calentamiento"],
    sesiones_recomendadas: 10,
    frecuencia: "2 veces por semana"
  },
  {
    id: "dmt_2",
    name: "DMT Tipo II — Contracción Supraglótica",
    description: "Aproximación excesiva de bandas ventriculares. Foco en ensanchamiento faríngeo, SOVTE en tubo de agua y soplo aspirado.",
    exercise_ids: ["le_huche", "descenso_laringeo", "laxvox_agua", "soplo_escalonado", "oclusion_nasal", "trino_labial", "enfriamiento"],
    sesiones_recomendadas: 12,
    frecuencia: "2 a 3 veces por semana"
  },
  {
    id: "nodo_cordial",
    name: "Nódulos Cordales / Lesiones Exofíticas",
    description: "Edema en punto nodular por microtrauma. Foco en reeducación respiratoria, ataque suave, SOVTE y descontracturación.",
    exercise_ids: ["le_huche", "masaje_laringeo", "respiracion_abdominal", "soplo_escalonado", "laxvox_agua", "oclusion_nasal", "frases_balanceadas", "calentamiento", "enfriamiento"],
    sesiones_recomendadas: 14,
    frecuencia: "2 a 3 veces por semana",
    advertencia: "STOP: suspender ante dolor, disfonía súbita/afonía, sangrado o disnea y derivar al ORL. Prohibidos empuje glótico, ataque duro, carraspeo/tos fuerte y susurro sostenido.",
  },
  {
    id: "paralisis_cordal",
    name: "Parálisis Cordal / Incompetencia Glótica",
    description: "Déficit de cierre cordal. Foco en apoyo costodiafragmático, consonantes fricativas sonoras y resonancia anterior.",
    exercise_ids: ["pushing_terapeutico", "respiracion_abdominal", "expansion_costo_lateral", "fricativas_sonoras", "tubo_aire_libre", "popote_aire", "oclusion_nasal"],
    sesiones_recomendadas: 16,
    frecuencia: "2 veces por semana",
    advertencia: "Empuje solo con supervisión y en días alternos, con incompetencia confirmada por ORL. STOP ante dolor cervical, mareo, disnea o disfagia."
  },
  {
    id: "presbifonia",
    name: "Presbifonía / Atrofia Cordal",
    description: "Atrofia cordal senil con arqueamiento. Foco en incremento de tonicidad con popote estrecho y proyección vocal.",
    exercise_ids: ["expansion_costo_lateral", "tubo_aire_libre", "trino_labial", "fricativas_sonoras", "popote_aire", "frases_balanceadas", "calentamiento"],
    sesiones_recomendadas: 12,
    frecuencia: "2 veces por semana"
  },
  {
    id: "fonastenia",
    name: "Fonastenia / Fatiga Vocal Ocupacional",
    description: "Cansancio vocal en docentes y profesionales. Foco en economía vocal (SOVTE), resonancia y pausas vocales.",
    exercise_ids: ["rotacion_hombros", "respiracion_abdominal", "laxvox_agua", "tubo_aire_libre", "oclusion_nasal", "frases_balanceadas", "calentamiento", "enfriamiento"],
    sesiones_recomendadas: 8,
    frecuencia: "2 veces por semana"
  },
  {
    id: "rlf",
    name: "Reflujo Laringofaríngeo (RLF)",
    description: "Irritación interaritenoidea con carraspeo crónico. Foco en higiene digestiva estricta, hidratación y vibración suave.",
    exercise_ids: ["pautas_rlf", "descenso_laringeo", "laxvox_agua", "trino_labial", "oclusion_nasal", "enfriamiento"],
    sesiones_recomendadas: 8,
    frecuencia: "1 a 2 veces por semana",
    advertencia: "No carraspear, toser ni susurrar: deglución consciente y sorbos de agua. No acostarse antes de 2.5 h post-cena, cabecera 10-15 cm.",
  },
  {
    id: "edema_reinke",
    name: "Edema de Reinke / Degeneración Polipoidea",
    description: "Aumento de masa y laxitud en espacio de Reinke. Foco en disminución de impacto, resonancia y SOVTE.",
    exercise_ids: ["le_huche", "masaje_laringeo", "laxvox_agua", "soplo_escalonado", "oclusion_nasal", "calentamiento", "enfriamiento"],
    sesiones_recomendadas: 12,
    frecuencia: "2 veces por semana",
    advertencia: "STOP: suspender ante dolor, disfonía súbita, sangrado o disnea y derivar al ORL. SOVTE suave (inmersión máx. 2 cm).",
  },
  {
    id: "preparacion_vocal",
    name: "Acondicionamiento y Mantenimiento Vocal",
    description: "Rutina completa de preparación y cuidado para profesionales de la voz hablada y cantada.",
    exercise_ids: ["rotacion_hombros", "le_huche", "respiracion_abdominal", "laxvox_agua", "trino_labial", "oclusion_nasal", "frases_balanceadas", "calentamiento", "enfriamiento"],
    sesiones_recomendadas: 6,
    frecuencia: "diario o pre-jornada"
  }
];

const DEFAULT_SECTIONS: Section[] = [
  {
    id: "corporal",
    name: "Trabajo Corporal y Miofascial",
    description: "Relajación muscular, técnica de Le Huche, digitopresión y liberación miofascial cervicofacial",
    exercises: [
      {
        id: "le_huche",
        name: "Técnica de Relajación Diferencial (Le Huche)",
        description: "Secuencia respiratoria: inspiración nasal, espiración en /f/ y /sh/, apnea y descenso tensional.",
        steps: ["Inspire nasal abdominal 3s", "Espire en /f/ 4s", "Espire en /sh/ prolongado 6s", "Pausa apneica 2-3s relajando hombros", "Repita 8 a 10 ciclos"],
        duration_min: 5
      },
      {
        id: "shiatsu_cabeza",
        name: "Digitopresión Descontracturante Craneofacial y ATM",
        description: "Puntos de presión en vértex, sienes, ATM, maseteros y músculos suprahioideos.",
        steps: ["Vértex 30s circular", "Sienes 30s bilateral", "ATM con apertura mandibular 30s", "Maseteros 40s descendente", "Zona submandibular hacia hioides"],
        duration_min: 5
      },
      {
        id: "rotacion_hombros",
        name: "Movilización Articular Cervicoescapular",
        description: "Desbloqueo de cintura escapular y cuello para reducir el anclaje laríngeo superior.",
        steps: ["Círculos de hombros hacia atrás 10x", "Círculos hacia adelante 10x", "Inclinación lateral 15s por lado", "Rotación suave 10s por lado"],
        duration_min: 4
      }
    ]
  },
  {
    id: "laringeo",
    name: "Flexibilización y Descenso Laríngeo",
    description: "Masaje circumlaríngeo de Aronson, descenso laríngeo activo y liberación del espacio tirohioideo",
    exercises: [
      {
        id: "masaje_laringeo",
        name: "Masaje Circumlaríngeo Manual (Aronson/Farías)",
        description: "Masaje circular en espacio tirohioideo y láminas tiroideas para descender la laringe elevada.",
        steps: ["Palpe espacio tirohioideo bilateral", "Movimientos circulares suaves de anterior a posterior", "Desplace la laringe lateralmente", "Fonación simultánea en /u/ grave y relajada"],
        duration_min: 4
      },
      {
        id: "descenso_laringeo",
        name: "Bostezo-Suspiro Activo con Emisión Grave",
        description: "Facilita la apertura faríngea y el descenso fisiológico del hioides y laringe.",
        steps: ["Bostezo amplio sintiendo descenso laríngeo", "Suspiro sonoro en /u/ o /o/ sin ataque duro", "8 repeticiones pausadas"],
        duration_min: 3
      },
      {
        id: "oclusion_succion",
        name: "Técnica de Succión con Popote / Cucharita",
        description: "Estimula la ampliación faríngea y el descenso pasivo del complejo hio-laríngeo.",
        steps: ["Selle labios en popote estrecho", "Succiones suaves de 5-10s", "Emisión sostenida en tono cómodo", "6 ciclos con descanso"],
        duration_min: 3
      }
    ]
  },
  {
    id: "respiratorio",
    name: "Dinámica Respiratoria y Apoyo Costodiafragmático",
    description: "Coordinación fonorrespiratoria, expansión costolateral y dosificación del flujo subglótico",
    exercises: [
      {
        id: "respiracion_abdominal",
        name: "Respiración Costodiafragmática con Dosificación en /s/",
        description: "Reeducación ventilatoria baja para optimizar la presión subglótica sin tensión escapular.",
        steps: ["Inspire diafragmático", "Espire dosificando en fricativa /s/ constante", "Buscar >15s sin temblor", "6 series con pausa"],
        duration_min: 5
      },
      {
        id: "expansion_costo_lateral",
        name: "Expansión Costolateral y Apertura Torácica Baja",
        description: "Apertura de costillas flotantes para incrementar capacidad vital útil.",
        steps: ["Manos en costillas laterales", "Inspire empujando manos hacia afuera", "Conteo 1 al 10 manteniendo costillas abiertas"],
        duration_min: 4
      },
      {
        id: "soplo_escalonado",
        name: "Soplo Escalonado y Ataques Suaves",
        description: "Transición de flujo áfono en /h/ a sonoridad suave para erradicar el golpe de glotis.",
        steps: ["Inicio con soplo en /h/", "Introducir sonoridad progresiva /ha, he, hi, ho, hu/", "Verificar ausencia de golpe glótico"],
        duration_min: 4
      }
    ]
  },
  {
    id: "sovte",
    name: "Tracto Vocal Semiocluido (SOVTE)",
    description: "Tubo de resonancia sumergido en agua (Lax Vox), vibración labial/lingual y popotes delgados",
    exercises: [
      {
        id: "tubo_agua",
        name: "Lax Vox / Tubo Sumergido en Agua",
        description: "Fonación en tubo de silicona sumergido 1.5 cm en agua. Masaje glótico por contrapresión acústica.",
        steps: ["Tubo a 1.5 cm en agua", "Selle labios emitiendo /u/ sostenido con burbujeo parejo", "Glissandos ascendentes y descendentes suaves", "Series de 1 min hasta 5 min"],
        duration_min: 5
      },
      {
        id: "vibracion_labial",
        name: "Vibración de Labios y Lengua (Trill)",
        description: "Oscilación labial /brrr/ o lingual /rrr/ para equilibrar la impedancia acústica.",
        steps: ["Sostenga comisuras suavemente", "Vibración labial /brrr/ sostenida", "Sirenas tonales de grave a agudo"],
        duration_min: 4
      },
      {
        id: "popote_aire",
        name: "Fonación en Popote Delgado al Aire (Titze)",
        description: "Fonación en sorbete estrecho para elevar reactancia acústica y economía vocal.",
        steps: ["Popote estrecho entre labios", "Tonos sostenidos e intensidades variables", "Glissandos cubriendo tesitura modal"],
        duration_min: 4
      },
      {
        id: "consonantes_fricativas",
        name: "Consonantes Sonoras Sostenidas /v/, /z/, /j/",
        description: "Fricativas anteriores para potenciar vibración ósea y colocación en máscara.",
        steps: ["Emisión de /v/ labiodental sostenida", "Transición a vocal /vvv-aaaa/ sin corte", "Repetir con /z/ y /j/"],
        duration_min: 4
      }
    ]
  },
  {
    id: "resonancia",
    name: "Enfoque Resonancial y Proyección Vocal",
    description: "Humming nasal /m/, bostezo-vocal y lectura con frases balanceadas",
    exercises: [
      {
        id: "humming_m",
        name: "Resonancia Anterior con /m/ (Humming de Lessac)",
        description: "Colocación de la voz en máscara facial mediante oclusión bilabial relajada.",
        steps: ["Labios juntos sin apretar", "Emita /m/ conversacional sintiendo vibración labionasal", "Masticación sonora /mmmm-num-num/", "Palabras con nasal inicial"],
        duration_min: 4
      },
      {
        id: "escalas_vocalicas",
        name: "Escalas Vocálicas y Glissandos Controlados",
        description: "Flexibilidad cordal y balance cricotiroideo/tiroaritenoideo.",
        steps: ["Sirena de 5 notas ascendente y descendente", "Volumen moderado sin forzar", "Alternar vocales cerradas y abiertas"],
        duration_min: 5
      },
      {
        id: "frases_balanceadas",
        name: "Frases Fonéticamente Balanceadas para Transferencia",
        description: "Lectura proyectada para transferir los patrones funcionales al habla conversacional.",
        steps: ["Articulación clara y apertura bucal", "Pausas respiratorias adecuadas", "Proyección a 3 metros sin esfuerzo"],
        phrases: [
          "La mañana luminosa renueva la energía de las personas.",
          "Muchos músicos tocan melodías suaves junto al mar.",
          "El río transparente corre tranquilo entre las piedras.",
          "Un vaso de agua fresca alivia la sensación de fatiga."
        ],
        duration_min: 6
      }
    ]
  },
  {
    id: "higiene",
    name: "Higiene y Pautas Preventivas",
    description: "Calentamiento, enfriamiento, hidratación y prevención del reflujo laringofaríngeo",
    exercises: [
      {
        id: "calentamiento",
        name: "Protocolo de Calentamiento Vocal Integral",
        description: "Rutina pre-exigencia de 6 minutos para preparar la viscosidad de la mucosa vocal.",
        steps: ["Respiración y relajación cervical 1 min", "Masaje laríngeo y bostezos 1 min", "Vibración labial /brrr/ con glissandos 2 min", "Humming /m/ y frases 2 min"],
        duration_min: 6
      },
      {
        id: "enfriamiento",
        name: "Protocolo de Enfriamiento y Reposo",
        description: "Desaceleración funcional post-exigencia para evitar edema reactivo.",
        steps: ["Respiración diafragmática lenta con /sh/ 2 min", "Bostezos y suspiros graves /u/ 1 min", "Masaje facial y cervical 1 min", "Hidratación y reposo vocal"],
        duration_min: 5
      },
      {
        id: "pautas_rlf",
        name: "Pautas Antirreflujo Laringofaríngeo (RLF)",
        description: "Higiene digestiva para controlar la irritación ácida/pepsínica de la comisura posterior.",
        steps: ["No acostarse antes de 2.5h post-cena", "Elevar cabecera de la cama 10-15 cm", "Disminuir café, mate caliente, alcohol y picantes", "Hidratación fraccionada en pequeños sorbos"],
        duration_min: 3
      }
    ]
  }
];

export default function CuadernilloModule({ pacienteId, initialExerciseIds, onArmarPractica }: Props) {
  const clinical = useClinical();
  const { user } = useAuth();
  const [enviandoWA, setEnviandoWA] = useState(false);
  const [enviandoMail, setEnviandoMail] = useState(false);
  const [msgEnvio, setMsgEnvio] = useState('');
  const [sections, setSections] = useState<Section[]>(DEFAULT_SECTIONS);
  const [presets, setPresets] = useState<Preset[]>(DEFAULT_PRESETS);
  const [selectedPresets, setSelectedPresets] = useState<string[]>([]);
  const [selectedExercises, setSelectedExercises] = useState<string[]>(initialExerciseIds || []);
  const [titulo, setTitulo] = useState('Cuadernillo Terapéutico Vocal');
  const [sesiones, setSesiones] = useState(8);
  const [notas, setNotas] = useState('');
  // Nombre editable (el PDF lo exige) + fecha de inicio editable.
  const [nombrePaciente, setNombrePaciente] = useState('');
  const [fechaInicio, setFechaInicio] = useState(() => hoyAR());
  const [generating, setGenerating] = useState(false);
  const [pdfUrl, setPdfUrl] = useState('');
  const [motorExport, setMotorExport] = useState<'reportlab_vector' | 'html_pdf' | 'figma'>('reportlab_vector');
  const [exportMsg, setExportMsg] = useState('');
  const [loading, setLoading] = useState(false);
  const [showEmailModal, setShowEmailModal] = useState(false);
  const [emailBody, setEmailBody] = useState('');
  const [showMembrete, setShowMembrete] = useState(false);
  const [sugerencias, setSugerencias] = useState<any[]>([]);
  const [expandiendo, setExpandiendo] = useState(false);
  const [seccionExpandir, setSeccionExpandir] = useState('sovte');
  const [expandMsg, setExpandMsg] = useState('');
  // Plan clínico por áreas (/api/cuadernillo/plan): áreas a trabajar según
  // el paciente y al menos 3 variantes por área.
  const [plan, setPlan] = useState<any | null>(null);
  const [planCargando, setPlanCargando] = useState(false);
  const [asegurarAreas, setAsegurarAreas] = useState<boolean>(() => {
    try { return localStorage.getItem('vocalislab_asegurar_areas') !== '0'; } catch { return true; }
  });
  const [fichas, setFichas] = useState<any[]>([]);
  const [fichaAbierta, setFichaAbierta] = useState<string | null>(null);
  // Banco de imágenes (Supabase Storage): archivos + galería ordenada por ejercicio.
  const [bancoArchivos, setBancoArchivos] = useState<any[]>([]);
  const [imgAsignadas, setImgAsignadas] = useState<Record<string, string>>({});
  const [imgGalerias, setImgGalerias] = useState<Record<string, any[]>>({});
  const [imgPickerEx, setImgPickerEx] = useState<string | null>(null);
  const [subiendoImg, setSubiendoImg] = useState(false);
  const [imgMsg, setImgMsg] = useState('');
  const [profesional, setProfesional] = useState<Record<string, string>>(() => {
    try {
      const raw = localStorage.getItem('vocalislab_profesional');
      if (raw) {
        // Firma como fonoaudiólogo: limpia el "Lic." guardado por versiones viejas.
        const p = JSON.parse(raw);
        const nombre = String(p.profesional_nombre || '').replace(/^\s*lic(enciad[oa])?\.?\s*/i, '').trim();
        p.profesional_nombre = /^matias perez$/i.test(nombre) ? 'Matías Pérez' : nombre;
        if (/\blic(enciad[oa]|enciatura)?\b/i.test(String(p.profesional_titulo || ''))) {
          p.profesional_titulo = 'Fonoaudiólogo';
        }
        return p;
      }
    } catch {}
    return {
      profesional_nombre: 'Matías Pérez',
      profesional_titulo: 'Fonoaudiólogo',
      profesional_matricula: '',
      profesional_telefono: '',
      profesional_email: '',
      profesional_instagram: '',
      profesional_direccion: 'Consultorio',
      profesional_logo_url: '',
    };
  });

  const setProf = (k: string, v: string) => {
    setProfesional(prev => {
      const next = { ...prev, [k]: v };
      try {
        localStorage.setItem('vocalislab_profesional', JSON.stringify(next));
      } catch {}
      return next;
    });
  };

  const pacienteNombreClinico = clinical.data.paciente?.nombre_completo || '';
  // Pacientes de centros con cuadernillo propio (Fonoar): no se genera uno.
  const centroPaciente = centroPorId(clinical.data.paciente?.centro);
  // Cuadernillo propio del centro (Fonoar): se muestra tal cual está cargado.
  const [cuadFonoar, setCuadFonoar] = useState<any>(null);
  const [errorFonoar, setErrorFonoar] = useState('');
  const [verFonoar, setVerFonoar] = useState(false);
  useEffect(() => {
    if (!centroPaciente?.cuadernilloPropio && !verFonoar) return;
    if (cuadFonoar) return;
    setErrorFonoar('');
    fetch(`${BACKEND_URL}/api/cuadernillos/fonoar`)
      .then(async r => { const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.detail || `el servidor respondió ${r.status}`); return j; })
      .then(setCuadFonoar)
      .catch(e => setErrorFonoar(`No se pudo cargar el cuadernillo de Fonoar: ${e.message}. Si recién se publicó una versión nueva, esperá unos minutos y recargá.`));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [centroPaciente?.cuadernilloPropio, verFonoar]);
  // El nombre del PDF: editable, pre-cargado desde la ficha clínica.
  const pacienteNombre = nombrePaciente || pacienteNombreClinico;
  const pacienteTelefono = (clinical.data.paciente?.telefono || '').replace(/\D/g, '');
  const pacienteEmail = clinical.data.paciente?.email || '';
  // Diagnóstico para el guardia de seguridad clínica (contraindicaciones)
  const diagnosticoTexto = [
    clinical.data.anamnesis?.diagnostico_orl || '',
    clinical.data.anamnesis?.motivo_consulta || '',
  ].filter(Boolean).join(' — ');
  const [alertasSeguridad, setAlertasSeguridad] = useState<any[]>([]);

  // Pre-chequeo en vivo: avisar si algún seleccionado está contraindicado
  useEffect(() => {
    if (!selectedExercises.length || !diagnosticoTexto) {
      setAlertasSeguridad([]);
      return;
    }
    const t = setTimeout(async () => {
      try {
        const fd = new FormData();
        fd.append('ejercicios_json', JSON.stringify(selectedExercises));
        fd.append('diagnostico_texto', diagnosticoTexto);
        const r = await fetch(`${BACKEND_URL}/api/cuadernillo/verificar`, { method: 'POST', body: fd });
        if (r.ok) {
          const data = await r.json();
          setAlertasSeguridad(data.excluidos || []);
        }
      } catch {}
    }, 500);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedExercises.join(','), diagnosticoTexto]);

  useEffect(() => {
    if (initialExerciseIds && initialExerciseIds.length > 0) {
      setSelectedExercises(initialExerciseIds);
      setTitulo('Cuadernillo — Prescripción Fonoaudiológica');
      if (asegurarAreas) armarPlan(initialExerciseIds);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialExerciseIds]);

  useEffect(() => {
    loadBank();
    cargarBancoImg();
  }, []);

  const cargarBancoImg = async () => {
    try {
      const r = await fetch(`${BACKEND_URL}/api/ejercicios/imagenes/banco`);
      if (r.ok) {
        const data = await r.json();
        if (data.ok) {
          setBancoArchivos(data.archivos || []);
          setImgGalerias(data.galerias || {});
          setImgAsignadas(data.asignadas || {});
        } else if (data.error) {
          setImgMsg(data.error);
        }
      }
    } catch {}
  };

  const galeriaActual = (): any[] => (imgPickerEx ? (imgGalerias[imgPickerEx] || []) : []);

  const asignarImagenBanco = async (storagePath: string) => {
    if (!imgPickerEx) return;
    setSubiendoImg(true);
    setImgMsg('');
    try {
      const r = await fetch(`${BACKEND_URL}/api/ejercicios/imagen/asignar`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ exercise_id: imgPickerEx, storage_path: storagePath }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo asignar');
      await cargarBancoImg();
      setImgMsg('Imagen agregada a la galería ✓ (saldrá en el PDF)');
    } catch (e: any) {
      setImgMsg(`Error asignando imagen: ${e.message || e}`);
    } finally {
      setSubiendoImg(false);
    }
  };

  const subirImagenEjercicio = async (file: File | undefined) => {
    if (!file || !imgPickerEx) return;
    setSubiendoImg(true);
    setImgMsg('');
    try {
      const fd = new FormData();
      fd.append('exercise_id', imgPickerEx);
      fd.append('archivo', file);
      const r = await fetch(`${BACKEND_URL}/api/ejercicios/imagen`, { method: 'POST', body: fd });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo subir');
      await cargarBancoImg();
      setImgMsg('Imagen subida y agregada ✓ (saldrá en el PDF)');
    } catch (e: any) {
      setImgMsg(`Error subiendo imagen: ${e.message || e}`);
    } finally {
      setSubiendoImg(false);
    }
  };

  const quitarImagenPosicion = async (orden: number) => {
    if (!imgPickerEx) return;
    setSubiendoImg(true);
    setImgMsg('');
    try {
      const r = await fetch(`${BACKEND_URL}/api/ejercicios/imagen/${imgPickerEx}/${orden}`, { method: 'DELETE' });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo quitar');
      await cargarBancoImg();
      setImgMsg('Imagen quitada y archivo borrado ✓');
    } catch (e: any) {
      setImgMsg(`Error: ${e.message || e}`);
    } finally {
      setSubiendoImg(false);
    }
  };

  const vaciarGaleria = async () => {
    if (!imgPickerEx) return;
    if (!confirm('¿Quitar todas las imágenes de este ejercicio? Se borran también sus archivos.')) return;
    setSubiendoImg(true);
    setImgMsg('');
    try {
      const r = await fetch(`${BACKEND_URL}/api/ejercicios/imagen/${imgPickerEx}`, { method: 'DELETE' });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo vaciar');
      await cargarBancoImg();
      setImgMsg('Galería vaciada (vuelve el dibujo vectorial)');
    } catch (e: any) {
      setImgMsg(`Error: ${e.message || e}`);
    } finally {
      setSubiendoImg(false);
    }
  };

  const moverImagen = async (orden: number, dir: -1 | 1) => {
    if (!imgPickerEx) return;
    const gal = [...galeriaActual()].sort((a, b) => a.orden - b.orden);
    const i = gal.findIndex(g => g.orden === orden);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= gal.length) return;
    [gal[i], gal[j]] = [gal[j], gal[i]];
    setSubiendoImg(true);
    setImgMsg('');
    try {
      const r = await fetch(`${BACKEND_URL}/api/ejercicios/imagen/orden`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ exercise_id: imgPickerEx, items: gal.map(g => ({ storage_path: g.storage_path, image_url: g.image_url, epigrafe: g.epigrafe || '' })) }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo reordenar');
      await cargarBancoImg();
    } catch (e: any) {
      setImgMsg(`Error reordenando: ${e.message || e}`);
    } finally {
      setSubiendoImg(false);
    }
  };

  const guardarEpigrafe = async (orden: number, epigrafe: string) => {
    if (!imgPickerEx) return;
    try {
      const r = await fetch(`${BACKEND_URL}/api/ejercicios/imagen/epigrafe`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ exercise_id: imgPickerEx, orden, epigrafe }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo guardar');
      setImgGalerias(prev => ({
        ...prev,
        [imgPickerEx]: (prev[imgPickerEx] || []).map(g => g.orden === orden ? { ...g, epigrafe } : g),
      }));
      setImgMsg('Epígrafe guardado ✓');
    } catch (e: any) {
      setImgMsg(`Error: ${e.message || e}`);
    }
  };

  const borrarArchivoBanco = async (path: string) => {
    if (!confirm(`¿Borrar "${path}" del banco? Se desasigna donde esté usado.`)) return;
    setSubiendoImg(true);
    setImgMsg('');
    try {
      const r = await fetch(`${BACKEND_URL}/api/ejercicios/imagenes/banco/${encodeURIComponent(path)}`, { method: 'DELETE' });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'No se pudo borrar');
      await cargarBancoImg();
      setImgMsg('Archivo borrado del banco ✓');
    } catch (e: any) {
      setImgMsg(`Error: ${e.message || e}`);
    } finally {
      setSubiendoImg(false);
    }
  };

  // Pre-cargar el nombre desde la ficha clínica (sigue siendo editable).
  useEffect(() => {
    if (pacienteNombreClinico && !nombrePaciente) setNombrePaciente(pacienteNombreClinico);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pacienteNombreClinico]);

  const loadBank = async () => {
    try {
      const r = await fetch(`${BACKEND_URL}/api/ejercicios`);
      if (r.ok) {
        const data = await r.json();
        if (data.sections && data.sections.length > 0) setSections(data.sections);
        if (data.presets && data.presets.length > 0) setPresets(data.presets);
        if (data.fichas_clinicas && data.fichas_clinicas.length > 0) setFichas(data.fichas_clinicas);
      }
    } catch {
      // DEFAULT_PRESETS and DEFAULT_SECTIONS are already present as fallbacks
    }
    try {
      const r2 = await fetch(`${BACKEND_URL}/api/ejercicios/ia?estado=pendiente`);
      if (r2.ok) setSugerencias(await r2.json());
    } catch {}
  };

  const expandirBanco = async () => {
    setExpandiendo(true);
    setExpandMsg('');
    try {
      const r = await fetch(`${BACKEND_URL}/api/ejercicios/expandir`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ seccion_id: seccionExpandir, cantidad: 3 }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok || !data.ok) throw new Error(data.detail || `Error ${r.status}`);
      setExpandMsg(`${(data.creados || []).length} ejercicios sugeridos. Revisalos abajo.`);
      const r2 = await fetch(`${BACKEND_URL}/api/ejercicios/ia?estado=pendiente`);
      if (r2.ok) setSugerencias(await r2.json());
    } catch (e: any) {
      setExpandMsg(e.message || 'No se pudieron generar ejercicios nuevos');
    }
    setExpandiendo(false);
  };

  const moderarSugerencia = async (id: string, estado: 'aprobado' | 'descartado') => {
    try {
      const fd = new FormData();
      fd.append('estado', estado);
      await fetch(`${BACKEND_URL}/api/ejercicios/ia/${id}`, { method: 'PUT', body: fd });
      setSugerencias(prev => prev.filter(s => s.id !== id));
      if (estado === 'aprobado') loadBank();
    } catch {}
  };

  const applyPreset = (presetId: string) => {
    // Multi-select: combina 2+ presets (unión sin duplicados)
    const next = selectedPresets.includes(presetId)
      ? selectedPresets.filter(id => id !== presetId)
      : [...selectedPresets, presetId];
    setSelectedPresets(next);
    const activos = presets.filter(p => next.includes(p.id));
    const union: string[] = [];
    activos.forEach(p => p.exercise_ids.forEach(eid => {
      if (!union.includes(eid)) union.push(eid);
    }));
    setSelectedExercises(union);
    if (activos.length > 0) {
      setSesiones(Math.max(...activos.map(p => p.sesiones_recomendadas)));
      const nombres = activos.map(p => p.name).join(' + ');
      setTitulo(`Cuadernillo — ${nombres.slice(0, 90)}`);
    }
  };

  const limpiarPresets = () => {
    setSelectedPresets([]);
    setSelectedExercises([]);
  };

  const toggleExercise = (id: string) => {
    setSelectedExercises(prev =>
      prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id]
    );
    setSelectedPresets([]);
  };

  const getAllExercises = (): Exercise[] => {
    const all: Exercise[] = [];
    sections.forEach(s => s.exercises.forEach(e => all.push({ ...e, seccion_id: s.id } as Exercise)));
    return all;
  };

  const getSelectedDetails = (ids: string[] = selectedExercises): Exercise[] => {
    // Respeta el orden de `ids` (el plan ordena por área terapéutica).
    const porId = new Map(getAllExercises().map(e => [e.id, e] as [string, Exercise]));
    return ids.map(id => porId.get(id)).filter((e): e is Exercise => Boolean(e));
  };

  /** Completa la selección por áreas según los datos del paciente. Devuelve
   *  los ids del plan (o null si falló). Nunca quita lo elegido. */
  const armarPlan = async (ids: string[] = selectedExercises): Promise<string[] | null> => {
    setPlanCargando(true);
    try {
      const r = await fetch(`${BACKEND_URL}/api/cuadernillo/plan`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ejercicios_ids: ids, clinica: clinical.data, secciones: sections }),
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok || !data.ok) throw new Error(data.error || `Error ${r.status}`);
      setPlan(data);
      setSelectedExercises(data.ejercicios_ids);
      return data.ejercicios_ids as string[];
    } catch (e: any) {
      setExportMsg(`No se pudo completar por áreas: ${e?.message || 'error de conexión'}`);
      return null;
    } finally {
      setPlanCargando(false);
    }
  };

  const cambiarAsegurarAreas = (v: boolean) => {
    setAsegurarAreas(v);
    try { localStorage.setItem('vocalislab_asegurar_areas', v ? '1' : '0'); } catch {}
  };

  const handleGenerate = async () => {
    if (centroPaciente?.cuadernilloPropio && !confirm(
      `${pacienteNombreClinico || 'Este paciente'} se atiende en ${centroPaciente.nombre}, que entrega su propio cuadernillo.\n\n¿Generar igual un cuadernillo de la app?`)) {
      return;
    }
    if (!selectedExercises.length) {
      alert('Seleccioná al menos un ejercicio terapéutico.');
      return;
    }
    if (!pacienteNombre.trim()) {
      alert('Completá el nombre del paciente (campo "Paciente" en Datos del cuadernillo).');
      return;
    }
    setGenerating(true);
    setExportMsg('');
    try {
      let ids = selectedExercises;
      if (asegurarAreas) {
        const delPlan = await armarPlan(selectedExercises);
        if (delPlan) ids = delPlan;
      }
      const selected = getSelectedDetails(ids);
      const presetsActivos = presets.filter(p => selectedPresets.includes(p.id));
      const contrato = {
        frecuencia: presetsActivos.map(p => p.frecuencia).join(' / ') || '2 veces por semana',
        duracion_sesion: '30 minutos',
        pautas_ausencias: 'Avisar con 24h de anticipación.',
      };
      // Advertencias STOP de los presets activos → se imprimen en el PDF.
      const advertencias = presetsActivos
        .map(p => (p as any).advertencia)
        .filter((a): a is string => Boolean(a && String(a).trim()));
      // Motores editoriales externos (Figma / HTML) vía plantillas_engine
      if (motorExport !== 'reportlab_vector') {
        const r = await fetch(`${BACKEND_URL}/api/cuadernillo/exportar-plantilla`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            motor: motorExport,
            paciente_id: pacienteId || '',
            paciente_nombre: pacienteNombre.trim(),
            titulo,
            cantidad_sesiones: sesiones,
            ejercicios: selected,
            contrato,
            notas,
            profesional,
            advertencias,
            fecha_inicio: fechaInicio,
          }),
        });
        const ctype0 = r.headers.get('content-type') || '';
        if (motorExport === 'html_pdf') {
          if (r.ok && ctype0.includes('pdf')) {
            const blob = await r.blob();
            setPdfUrl(URL.createObjectURL(blob));
            setExportMsg('PDF editorial generado (open-source, automático).');
          } else {
            const data = await r.json().catch(() => null);
            if (data && (data as any).html_code) {
              // Fallback: WeasyPrint no disponible → vista HTML imprimible
              const w = window.open('', '_blank');
              if (w) {
                w.document.write((data as any).html_code);
                w.document.close();
                setExportMsg('Vista editorial abierta: usá Imprimir → Guardar como PDF.');
              }
            } else {
              throw new Error((data as any)?.detail || 'Error exportando plantilla');
            }
          }
          setGenerating(false);
          return;
        }
        const data = await r.json();
        if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Error exportando plantilla');
        if (data.pdf_url) {
          window.open(data.pdf_url, '_blank');
          setExportMsg('PDF generado con Figma.');
        } else {
          throw new Error('Respuesta sin PDF ni HTML');
        }
        setGenerating(false);
        return;
      }
      const fd = new FormData();
      fd.append('paciente_id', pacienteId || '');
      fd.append('paciente_nombre', pacienteNombre.trim());
      fd.append('fecha_inicio', fechaInicio);
      fd.append('titulo', titulo);
      fd.append('sesiones', String(sesiones));
      fd.append('ejercicios_json', JSON.stringify(selected));
      fd.append('contrato_json', JSON.stringify(contrato));
      fd.append('notas', notas);
      fd.append('profesional_json', JSON.stringify(profesional));
      fd.append('diagnostico_texto', diagnosticoTexto);
      fd.append('advertencias_json', JSON.stringify(advertencias));

      const r = await fetch(`${BACKEND_URL}/api/cuadernillo/generar`, { method: 'POST', body: fd });
      const data = await r.json();
      if (data.ok && data.pdf_base64) {
        const bin = atob(data.pdf_base64);
        const arr = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
        const blob = new Blob([arr], { type: 'application/pdf' });
        setPdfUrl(URL.createObjectURL(blob));
        const excl = data.excluidos_seguridad || [];
        setAlertasSeguridad(excl);
        if (excl.length > 0) {
          setExportMsg(`PDF generado. Excluidos por seguridad clínica: ${excl.map((x: any) => x.name || x.id).join(', ')}.`);
        }
      } else {
        alert(data.error || 'Error generando el PDF del cuadernillo');
      }
    } catch (e: any) {
      const msg = e?.message || 'Error de conexión generando cuadernillo.';
      setExportMsg(msg);
      alert(msg);
    }
    setGenerating(false);
  };

  const downloadPdf = () => {
    if (!pdfUrl) return;
    const a = document.createElement('a');
    a.href = pdfUrl;
    a.download = `${titulo.replace(/\s+/g, '_')}.pdf`;
    a.click();
  };

  const mensajeClinico = () => {
    const nombre = pacienteNombre || 'paciente';
    return `Hola ${nombre}, te comparto tu ${titulo} (${sesiones} sesiones).\n\n${notas ? `Indicaciones: ${notas}\n\n` : ''}Descargá el PDF adjunto en este chat/correo y realizá los ejercicios según la dosificación indicada. Ante cualquier duda o molestia, escribime.\n\n${firmaProfesional()}`;
  };

  const compartirWhatsApp = () => {
    const base = pacienteTelefono
      ? `https://wa.me/${pacienteTelefono}?text=`
      : `https://api.whatsapp.com/send?text=`;
    window.open(base + encodeURIComponent(mensajeClinico()), '_blank');
  };

  const abrirEmailModal = () => {
    setEmailBody(mensajeClinico());
    setShowEmailModal(true);
  };

  const pdfUrlABase64 = async (): Promise<string> => {
    const blob = await (await fetch(pdfUrl)).blob();
    return await new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => resolve(String(fr.result).split(',')[1]);
      fr.onerror = reject;
      fr.readAsDataURL(blob);
    });
  };

  const enviarWhatsAppDirecto = async () => {
    if (!pdfUrl || !pacienteTelefono) {
      alert('Generá el PDF y verificá que el paciente tenga teléfono.');
      return;
    }
    setEnviandoWA(true);
    setMsgEnvio('');
    try {
      const b64 = await pdfUrlABase64();
      const r = await fetch(`${BACKEND_URL}/api/whatsapp/enviar-cuadernillo`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          to: pacienteTelefono,
          pdf_base64: b64,
          filename: `${titulo.replace(/\s+/g, '_')}.pdf`,
          caption: mensajeClinico().slice(0, 1000),
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || 'Error enviando WhatsApp');
      setMsgEnvio(`WhatsApp enviado ✓ (${data.message_id || 'ok'})`);
    } catch (e: any) {
      setMsgEnvio(`WhatsApp: ${e.message || 'error'}. Probá el botón WhatsApp manual.`);
    } finally {
      setEnviandoWA(false);
    }
  };

  const enviarEmailDirecto = async () => {
    if (!pdfUrl || !pacienteEmail) {
      alert('Generá el PDF y verificá que el paciente tenga email.');
      return;
    }
    if (!user?.id) {
      alert('Iniciá sesión con Google para enviar por Gmail.');
      return;
    }
    setEnviandoMail(true);
    setMsgEnvio('');
    try {
      const b64 = await pdfUrlABase64();
      const r = await fetch(`${BACKEND_URL}/api/gmail/enviar`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_id: user.id,
          to: pacienteEmail,
          subject: titulo,
          body: mensajeClinico(),
          pdf_base64: b64,
          filename: `${titulo.replace(/\s+/g, '_')}.pdf`,
        }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || 'Error enviando email');
      setMsgEnvio(`Email enviado ✓ a ${pacienteEmail}`);
    } catch (e: any) {
      setMsgEnvio(`Email: ${e.message || 'error'}`);
    } finally {
      setEnviandoMail(false);
    }
  };

  return (
    <div className="max-w-6xl mx-auto w-full space-y-6">
      {/* Cuadernillo de Fonoar: el que usan los pacientes de ese centro */}
      {(centroPaciente?.cuadernilloPropio || verFonoar) ? (
        <div className="p-5 rounded-2xl bg-white/80 dark:bg-white/5 border border-indigo-300 dark:border-indigo-500/40 space-y-3">
          <div className="flex flex-wrap items-start gap-3">
            <div className="flex-1 min-w-0">
              <p className="text-base font-black text-slate-900 dark:text-white">Cuadernillo de Fonoar</p>
              <p className="text-xs text-slate-600 dark:text-slate-300 mt-0.5">
                {centroPaciente?.cuadernilloPropio
                  ? `${pacienteNombreClinico || 'Este paciente'} se atiende en ${centroPaciente.nombre} y trabaja con este cuadernillo. No hace falta generar otro.`
                  : 'Vista del cuadernillo de Fonoar (referencia).'}
              </p>
            </div>
            {pacienteId && onArmarPractica && (
              <button onClick={() => onArmarPractica('fonoar')}
                className="px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold">
                Armar la práctica en casa con este cuadernillo
              </button>
            )}
            {!centroPaciente?.cuadernilloPropio && (
              <button onClick={() => setVerFonoar(false)} className="text-xs text-slate-500 underline">Cerrar</button>
            )}
          </div>
          {errorFonoar ? <p className="text-xs text-red-600">{errorFonoar}</p> : !cuadFonoar ? <p className="text-xs text-slate-500">Cargando el cuadernillo…</p> : (
            <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {cuadFonoar.areas.map((a: any) => (
                <div key={a.area} className="rounded-xl border border-slate-200 dark:border-white/10 p-3">
                  <p className="text-[11px] font-bold uppercase tracking-wide text-indigo-600 dark:text-indigo-300 mb-1.5">{a.area}</p>
                  <ul className="space-y-1">
                    {a.ejercicios.map((e: any) => (
                      <li key={`${e.numero}-${e.nombre}`} className="text-xs text-slate-800 dark:text-slate-200 flex gap-2">
                        <span className="font-bold tabular-nums w-10 shrink-0">{e.numero === 'Rutina' ? '—' : e.numero}</span>
                        <span className="flex-1">{e.nombre}<span className="block text-[10px] text-slate-500">Guía: {e.guia}</span></span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
          {cuadFonoar?.aviso && <p className="text-[10px] text-slate-500">{cuadFonoar.aviso}</p>}
          {centroPaciente?.cuadernilloPropio && (
            <p className="text-[11px] text-slate-500">Si igual necesitás un cuadernillo de la app para este paciente, armalo abajo (se pide confirmación al generarlo).</p>
          )}
        </div>
      ) : (
        <div className="flex flex-wrap gap-2 text-xs">
          <button onClick={() => setVerFonoar(true)} className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-white/10 font-semibold">Ver cuadernillo de Fonoar</button>
          {pacienteId && onArmarPractica && (<>
            <button onClick={() => onArmarPractica('cuadernillo')} className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-white/10 font-semibold">Práctica en casa con su cuadernillo de la app</button>
            <button onClick={() => onArmarPractica('tvso')} className="px-3 py-1.5 rounded-lg border border-slate-300 dark:border-white/10 font-semibold">Práctica de tracto vocal semiocluido (tubos)</button>
          </>)}
        </div>
      )}
      {/* Alerta de seguridad clínica (contraindicaciones vs diagnóstico) */}
      {alertasSeguridad.length > 0 && (
        <div className="p-4 rounded-2xl bg-red-500/10 border border-red-500/30 space-y-1">
          <p className="text-xs font-black text-red-600 dark:text-red-400">
            ⚠ Conflicto clínico con el diagnóstico ({alertasSeguridad.length}): estos ejercicios NO saldrán en el PDF
          </p>
          {alertasSeguridad.map((a: any) => (
            <p key={a.id} className="text-xs text-red-600/90 dark:text-red-300">
              • <strong>{a.name || a.id}</strong> — {a.motivo}
            </p>
          ))}
        </div>
      )}
      {/* Header Banner */}
      <div className="bg-gradient-to-r from-indigo-900/60 via-purple-900/40 to-slate-900/80 backdrop-blur-xl border border-indigo-500/20 rounded-2xl p-6 shadow-xl flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <span className="text-[10px] font-bold tracking-widest uppercase bg-indigo-500/20 text-indigo-300 border border-indigo-500/30 px-2.5 py-1 rounded-full">
            Terapéutica Vocal Basada en Evidencia
          </span>
          <h2 className="text-2xl font-black text-white mt-2 flex items-center gap-2">
            <FileText className="text-indigo-400" /> Prescripción de Cuadernillo Terapéutico
          </h2>
          <p className="text-xs text-gray-300 max-w-2xl mt-1">
            Presets clínicos por patología cordal y biomecánica laríngea (DMT, Nódulos, Parálisis, Presbifonía, RLF, SOVTE) adaptados según Farías (2012, 2016) y Le Huche.
          </p>
        </div>
        <div className="flex flex-col gap-2 items-stretch">
          <div className="flex items-center gap-1 bg-slate-900/60 border border-indigo-500/20 rounded-xl p-1">
            {([
              { id: 'reportlab_vector', label: 'Vector interno' },
              { id: 'html_pdf', label: 'PDF editorial' },
              { id: 'figma', label: 'Figma' },
            ] as const).map((m) => (
              <button
                key={m.id}
                onClick={() => { setMotorExport(m.id); setPdfUrl(''); setExportMsg(''); }}
                className={`px-2.5 py-1.5 rounded-lg text-[10px] font-bold transition-all ${
                  motorExport === m.id
                    ? 'bg-indigo-600 text-white shadow'
                    : 'text-gray-400 hover:text-white hover:bg-white/5'
                }`}
                title={
                  m.id === 'reportlab_vector' ? 'PDF vectorial (motor interno: ejercicios + horario + TME)' :
                  m.id === 'html_pdf' ? 'PDF editorial automático open-source (WeasyPrint, sin cuotas)' :
                  'Exportar frame Figma a PDF (requiere FIGMA_ACCESS_TOKEN)'
                }
              >
                {m.label}
              </button>
            ))}
          </div>
          {exportMsg && (
            <p className="text-[10px] text-emerald-300 text-right">{exportMsg}</p>
          )}
        <div className="flex items-center gap-3">
          <button
            onClick={handleGenerate}
            disabled={generating || selectedExercises.length === 0}
            className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white font-semibold text-xs flex items-center gap-2 shadow-lg shadow-indigo-600/30 transition-all disabled:opacity-50 disabled:cursor-not-allowed"
          >
            {generating ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} />}
            {generating ? 'Generando PDF...' : `Generar Cuadernillo (${selectedExercises.length})`}
          </button>
          {pdfUrl && (
            <>
              <button
                onClick={downloadPdf}
                className="px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-xs flex items-center gap-2 shadow-lg shadow-emerald-600/30 transition-all"
              >
                <Download size={16} /> Descargar PDF
              </button>
              <button
                onClick={compartirWhatsApp}
                className="px-4 py-2.5 rounded-xl bg-[#25D366] hover:bg-[#1fb857] text-white font-semibold text-xs flex items-center gap-2 shadow-lg shadow-green-600/30 transition-all"
                title={pacienteTelefono ? `Enviar a ${pacienteTelefono}` : 'Compartir por WhatsApp'}
              >
                <MessageCircle size={16} /> WhatsApp
              </button>
              <button
                onClick={abrirEmailModal}
                className="px-4 py-2.5 rounded-xl bg-sky-600 hover:bg-sky-500 text-white font-semibold text-xs flex items-center gap-2 shadow-lg shadow-sky-600/30 transition-all"
                title={pacienteEmail ? `Enviar a ${pacienteEmail}` : 'Enviar por correo'}
              >
                <Mail size={16} /> Email
              </button>
              <button
                onClick={enviarWhatsAppDirecto}
                disabled={enviandoWA}
                className="px-4 py-2.5 rounded-xl bg-emerald-700 hover:bg-emerald-600 text-white font-semibold text-xs flex items-center gap-2 shadow-lg transition-all disabled:opacity-50"
                title="Enviar PDF directo por WhatsApp Cloud API (sin descargar)"
              >
                {enviandoWA ? <Loader2 size={16} className="animate-spin" /> : <Zap size={16} />} WA Directo
              </button>
              <button
                onClick={enviarEmailDirecto}
                disabled={enviandoMail}
                className="px-4 py-2.5 rounded-xl bg-indigo-700 hover:bg-indigo-600 text-white font-semibold text-xs flex items-center gap-2 shadow-lg transition-all disabled:opacity-50"
                title="Enviar PDF directo por Gmail (sin descargar)"
              >
                {enviandoMail ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />} Email Directo
              </button>
            </>
          )}
          {msgEnvio && (
            <p className="text-[11px] font-semibold text-gray-600 dark:text-gray-300 w-full">{msgEnvio}</p>
          )}
        </div>
        </div>
      </div>

      {/* Plan del paciente por áreas */}
      <div className="bg-white/80 dark:bg-white/5 backdrop-blur-xl rounded-2xl border border-gray-200 dark:border-white/10 p-5 shadow-sm">
        <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
          <h3 className="font-bold text-gray-900 dark:text-white flex items-center gap-2 text-sm">
            <Activity size={16} className="text-indigo-500" /> Plan del paciente por áreas
          </h3>
          <div className="flex items-center gap-3 flex-wrap">
            <label className="flex items-center gap-1.5 text-xs text-gray-600 dark:text-gray-300 cursor-pointer">
              <input type="checkbox" checked={asegurarAreas} onChange={e => cambiarAsegurarAreas(e.target.checked)} />
              Asegurar al menos 3 por área al generar
            </label>
            <button
              onClick={() => armarPlan()}
              disabled={planCargando}
              className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-50"
            >
              {planCargando ? <Loader2 size={13} className="animate-spin" /> : <Zap size={13} />}
              Completar por áreas del paciente
            </button>
          </div>
        </div>
        <p className="text-xs text-gray-500 dark:text-gray-400 mb-3">
          Lee diagnóstico, síntomas, GRBAS/RASATI, TME y S/Z, acústica, VHI-10, riesgo vocal y demanda
          vocal; decide qué áreas trabajar y completa cada una con variantes indicadas para este paciente.
          Lo que elegiste no se quita.
        </p>
        {plan && (
          <div className="space-y-3">
            {plan.perfil?.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {plan.perfil.filter((c: any) => c.peso >= 1).map((c: any) => (
                  <span key={c.condicion} title={(c.evidencia || []).join(' · ')}
                    className="text-[11px] px-2 py-0.5 rounded-full bg-indigo-50 dark:bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-500/30">
                    {c.etiqueta}
                  </span>
                ))}
              </div>
            )}
            <div className="grid md:grid-cols-2 gap-2">
              {plan.areas?.map((a: any) => (
                <div key={a.id} className="rounded-xl border border-gray-200 dark:border-white/10 p-3">
                  <p className="text-xs font-bold text-gray-900 dark:text-white flex items-center justify-between gap-2">
                    <span>{a.nombre}{a.prioritaria && <span className="ml-1.5 text-[10px] px-1.5 py-0.5 rounded bg-amber-100 dark:bg-amber-500/20 text-amber-800 dark:text-amber-300">prioritaria</span>}</span>
                    <span className={a.faltan ? 'text-amber-600' : 'text-emerald-600'}>{a.cantidad}/{a.objetivo}</span>
                  </p>
                  <p className="text-[11px] text-gray-500 dark:text-gray-400 mb-1.5">{a.motivo}</p>
                  <ul className="space-y-1">
                    {a.ejercicios.map((it: any) => (
                      <li key={it.id} className="text-[11px] leading-snug">
                        <span className={it.origen === 'agregado' ? 'text-indigo-600 dark:text-indigo-300 font-semibold' : 'text-gray-800 dark:text-gray-200 font-semibold'}>
                          {it.origen === 'agregado' ? '+ ' : '✓ '}{it.name}
                        </span>
                        <span className="text-gray-500 dark:text-gray-400"> — {it.motivo}</span>
                        {it.alerta && <span className="block text-red-600 font-semibold">⚠ {it.alerta}</span>}
                      </li>
                    ))}
                  </ul>
                  {a.aviso && <p className="text-[11px] text-amber-700 dark:text-amber-300 mt-1.5">{a.aviso}</p>}
                </div>
              ))}
            </div>
            {plan.excluidos?.length > 0 && (
              <p className="text-[11px] text-red-700 dark:text-red-300">
                <Shield size={12} className="inline mr-1" />
                No se agregaron por seguridad: {plan.excluidos.map((x: any) => `${x.name} (${x.motivo})`).join('; ')}.
              </p>
            )}
          </div>
        )}
      </div>

      {/* Presets por Patología (multi-select, agrupados por categoría) */}
      <div className="bg-white/80 dark:bg-white/5 backdrop-blur-xl rounded-2xl border border-gray-200 dark:border-white/10 p-5 shadow-sm">
        <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
          <h3 className="font-bold text-gray-900 dark:text-white flex items-center gap-2 text-sm">
            <Settings size={16} className="text-indigo-500" /> Presets Clínicos por Patología ({presets.length})
          </h3>
          <div className="flex items-center gap-2">
            <span className="text-[11px] text-gray-500 dark:text-gray-400">
              Podés combinar 2 o más presets: se unen los ejercicios
            </span>
            {selectedPresets.length > 0 && (
              <button
                onClick={limpiarPresets}
                className="text-[11px] font-bold px-2.5 py-1 rounded-lg border border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800"
              >
                Limpiar ({selectedPresets.length})
              </button>
            )}
          </div>
        </div>

        {['funcionales', 'organicas', 'minimas_estructurales', 'congenitas', 'mantenimiento'].map(cat => {
          const grupo = presets.filter(p => (p.categoria || 'mantenimiento') === cat);
          if (!grupo.length) return null;
          return (
            <div key={cat} className="mb-4 last:mb-0">
              <p className="text-[11px] font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400 mb-2">
                {CATEGORIA_LABELS[cat] || cat} ({grupo.length})
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {grupo.map(p => {
                  const isSelected = selectedPresets.includes(p.id);
                  return (
                    <button
                      key={p.id}
                      onClick={() => applyPreset(p.id)}
                      className={`text-left p-3.5 rounded-xl border text-xs transition-all duration-200 flex flex-col justify-between ${
                        isSelected
                          ? 'bg-indigo-600/15 border-indigo-500 text-indigo-950 dark:text-white ring-2 ring-indigo-500/30 shadow-md'
                          : 'bg-gray-50/70 dark:bg-white/[0.03] border-gray-200 dark:border-white/10 hover:border-indigo-400/50 hover:bg-indigo-50/50 dark:hover:bg-white/[0.06] text-gray-700 dark:text-gray-300'
                      }`}
                    >
                      <div>
                        <div className="flex items-center justify-between gap-1 mb-1">
                          <p className="font-bold text-gray-900 dark:text-white text-xs">{p.name}</p>
                          {isSelected && <CheckCircle2 size={14} className="text-indigo-500 shrink-0" />}
                        </div>
                        <p className="text-[11px] text-gray-500 dark:text-gray-400 leading-snug">{p.description}</p>
                        {(p as any).advertencia && (
                          <p className="mt-1.5 text-[10px] font-semibold text-amber-700 dark:text-amber-300 bg-amber-500/10 border border-amber-500/30 rounded-lg px-2 py-1 leading-snug">
                            ⚠ {(p as any).advertencia}
                          </p>
                        )}
                      </div>
                      <div className="mt-3 pt-2 border-t border-gray-200 dark:border-white/5 flex items-center justify-between text-[10px] text-gray-400">
                        <span className="font-semibold text-indigo-600 dark:text-indigo-400">{p.exercise_ids.length} ejercicios</span>
                        <span>{p.sesiones_recomendadas} ses. • {p.frecuencia}</span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>

      {/* Expansión IA del banco (Farías/Le Huche/Titze) + moderación */}
      <div className="bg-white/80 dark:bg-white/5 backdrop-blur-xl rounded-2xl border border-gray-200 dark:border-white/10 p-5 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-bold text-gray-900 dark:text-white text-sm flex items-center gap-2 mr-auto">
            <Sparkles size={16} className="text-purple-500" /> Expandir banco de ejercicios
          </h3>
          <select
            value={seccionExpandir}
            onChange={e => setSeccionExpandir(e.target.value)}
            className="px-3 py-2 bg-white dark:bg-[#0b0f19] border border-gray-300 dark:border-gray-700 text-gray-800 dark:text-gray-100 rounded-xl text-xs"
          >
            {sections.map(s => (
              <option key={s.id} value={s.id}>{s.name}</option>
            ))}
          </select>
          <button
            onClick={expandirBanco}
            disabled={expandiendo}
            className="px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-500 text-white font-bold text-xs flex items-center gap-2 disabled:opacity-50"
          >
            {expandiendo ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}
            {expandiendo ? 'Generando…' : 'Sugerir ejercicios'}
          </button>
        </div>
        <p className="text-[11px] text-gray-500 dark:text-gray-400">
          El sistema propone ejercicios nuevos con fundamento Farías/Le Huche/Titze. Nada entra al
          catálogo sin tu aprobación.
        </p>
        {expandMsg && <p className="text-xs font-semibold text-purple-700 dark:text-purple-300">{expandMsg}</p>}
        {sugerencias.length > 0 && (
          <div className="space-y-2 pt-1">
            {sugerencias.map(s => (
              <div key={s.id} className="p-3 rounded-xl bg-purple-500/5 border border-purple-500/25 space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-xs font-bold text-gray-900 dark:text-white">{s.name}</p>
                  <span className="text-[10px] text-purple-600 dark:text-purple-300 font-mono">{s.seccion_id}</span>
                </div>
                <p className="text-[11px] text-gray-500 dark:text-gray-400">{s.description}</p>
                {s.fundamento && (
                  <p className="text-[10px] text-gray-400 italic">Fundamento: {s.fundamento}</p>
                )}
                <div className="flex gap-2 pt-1">
                  <button
                    onClick={() => moderarSugerencia(s.id, 'aprobado')}
                    className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-bold"
                  >
                    Aprobar al catálogo
                  </button>
                  <button
                    onClick={() => moderarSugerencia(s.id, 'descartado')}
                    className="px-3 py-1.5 rounded-lg border border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-300 text-[11px] font-bold"
                  >
                    Descartar
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Exercise Catalogue by Section */}
      <div className="bg-white/80 dark:bg-white/5 backdrop-blur-xl rounded-2xl border border-gray-200 dark:border-white/10 p-5 shadow-sm space-y-6">
        <div className="flex items-center justify-between border-b border-gray-200 dark:border-white/10 pb-3">
          <div>
            <h3 className="font-bold text-gray-900 dark:text-white text-sm">
              Catálogo de Técnicas & Ejercicios
            </h3>
            <p className="text-xs text-gray-500 dark:text-gray-400">
              Personalizá la selección marcando o desmarcando los ejercicios para el paciente
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs font-semibold px-3 py-1.5 rounded-lg bg-indigo-50 dark:bg-indigo-950/40 text-indigo-600 dark:text-indigo-400 border border-indigo-200 dark:border-indigo-800/60">
            <span>{selectedExercises.length} seleccionados</span>
          </div>
        </div>

        {sections.map(section => (
          <div key={section.id} className="space-y-2">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-indigo-500" />
              <p className="text-xs font-bold uppercase tracking-wider text-gray-700 dark:text-gray-300">
                {section.name}
              </p>
              <span className="text-[10px] text-gray-400">({section.exercises.length})</span>
            </div>
            <p className="text-[11px] text-gray-500 dark:text-gray-400 -mt-1 mb-2 ml-4">
              {section.description}
            </p>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 ml-1">
              {section.exercises.map(ex => {
                const checked = selectedExercises.includes(ex.id);
                const ficha = fichas.find((f: any) => f.bank_id === ex.id || f.id === ex.id);
                const abierta = fichaAbierta === ex.id;
                return (
                  <div
                    key={ex.id}
                    className={`rounded-xl border transition-all ${
                      checked
                        ? 'bg-indigo-500/10 border-indigo-500/50'
                        : 'bg-gray-50/50 dark:bg-white/[0.02] border-gray-200 dark:border-white/5 hover:border-gray-300 dark:hover:border-white/15'
                    }`}
                  >
                    <label className="flex items-start gap-3 p-3 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleExercise(ex.id)}
                        className="mt-1 rounded text-indigo-600 focus:ring-indigo-500"
                      />
                      {/* Miniatura: primera imagen de la galería o dibujo vectorial */}
                      <button
                        onClick={e => { e.preventDefault(); e.stopPropagation(); setImgPickerEx(ex.id); setImgMsg(''); }}
                        title={(imgGalerias[ex.id]?.length || 0) > 0 ? `Galería: ${imgGalerias[ex.id].length} imagen(es) — clic para editar` : 'Elegir imágenes del banco para este ejercicio'}
                        className="shrink-0 w-14 h-14 rounded-lg overflow-hidden border border-gray-200 dark:border-white/10 bg-white dark:bg-white/5 flex items-center justify-center hover:border-indigo-400 transition-all relative"
                      >
                        {imgAsignadas[ex.id] ? (
                          <>
                            <img src={imgAsignadas[ex.id]} alt="" className="w-full h-full object-cover" />
                            {(imgGalerias[ex.id]?.length || 0) > 1 && (
                              <span className="absolute bottom-0 right-0 bg-indigo-600 text-white text-[9px] font-bold px-1.5 py-0.5 rounded-tl-lg">+{imgGalerias[ex.id].length - 1}</span>
                            )}
                          </>
                        ) : (
                          <ImageIcon size={20} className="text-gray-300 dark:text-gray-600" />
                        )}
                      </button>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center justify-between gap-2">
                          <p className="text-xs font-bold text-gray-900 dark:text-white truncate">{ex.name}</p>
                          {ex.duration_min && (
                            <span className="text-[10px] font-medium text-gray-400 shrink-0">{ex.duration_min} min</span>
                          )}
                        </div>
                        <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-0.5 line-clamp-2">{ex.description}</p>
                      {ficha && (
                        <button
                          onClick={e => { e.preventDefault(); setFichaAbierta(abierta ? null : ex.id); }}
                          className="mt-1 text-[10px] font-bold text-indigo-600 dark:text-indigo-400 hover:underline"
                        >
                          {abierta ? 'Ocultar ficha clínica' : `Ver ficha ${ficha.id} · ${ficha.fuente?.libro || ''}`.slice(0,60)}
                        </button>
                      )}
                      {ficha && abierta && (
                        <div className="mt-2 p-2.5 rounded-lg bg-white dark:bg-[#0b0f19] border border-indigo-200 dark:border-indigo-800/50 text-[11px] space-y-1.5">
                          <p><span className="font-bold">Categoría:</span> {ficha.categoria_terapeutica}</p>
                          <p><span className="font-bold">Indicaciones:</span> {Array.isArray(ficha.indicaciones) ? ficha.indicaciones.join(', ') : ficha.indicaciones}</p>
                          <p><span className="font-bold">Fundamento:</span> {ficha.fundamento}</p>
                          <p><span className="font-bold">Consigna:</span> {ficha.consigna}</p>
                          <p><span className="font-bold">Dosificación:</span> {ficha.dosificacion}</p>
                          <p><span className="font-bold">Precauciones:</span> {ficha.precauciones}</p>
                          <p><span className="font-bold">Efecto:</span> {ficha.efecto_inmediato}</p>
                          <p className="text-[10px] text-gray-500"><span className="font-bold">Fuente:</span> {ficha.fuente?.libro} — {ficha.fuente?.autores} {ficha.fuente?.capitulo ? `(${ficha.fuente.capitulo})` : ''}</p>
                          {ficha.bloqueo_exofiticas && <p className="text-[10px] font-bold text-red-600">⚠️ Excluido automáticamente si hay lesión exofítica (pushing)</p>}
                          <p className="text-[10px] text-gray-400">Triggers: GRBAS {ficha.triggers?.grbas?.join(',')} | RASAT {ficha.triggers?.rasati?.join(',')} | S/Z &gt;{ficha.triggers?.sz_min} | {ficha.triggers?.patologias?.slice(0,2).join(', ')}</p>
                        </div>
                      )}
                      {ex.steps && ex.steps.length > 0 && (
                        <div className="mt-2 space-y-0.5 pt-1.5 border-t border-gray-100 dark:border-white/5">
                          {ex.steps.slice(0, 3).map((st, i) => (
                            <p key={i} className="text-[10px] text-gray-400 truncate">• {st}</p>
                          ))}
                          {ex.steps.length > 3 && (
                            <p className="text-[9px] text-indigo-400 font-medium">+ {ex.steps.length - 3} pasos más</p>
                          )}
                        </div>
                      )}
                    </div>
                  </label>
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {/* Settings & Professional Contract Form */}
      <div className="bg-white/80 dark:bg-white/5 backdrop-blur-xl rounded-2xl border border-gray-200 dark:border-white/10 p-5 shadow-sm space-y-4">
        <h3 className="font-bold text-gray-900 dark:text-white text-sm flex items-center gap-2">
          <FileText size={16} className="text-indigo-500" /> Parámetros de Prescripción & Contrato Terapéutico
        </h3>

        {/* Membrete profesional (marca blanca del PDF) */}
        <div className="rounded-xl border border-indigo-200 dark:border-indigo-900/60 overflow-hidden">
          <button
            onClick={() => setShowMembrete(v => !v)}
            className="w-full flex items-center justify-between px-4 py-2.5 bg-indigo-50/60 dark:bg-indigo-950/30 text-xs font-bold text-indigo-800 dark:text-indigo-200"
          >
            <span>Membrete profesional del PDF (marca blanca — sin logos de plataforma)</span>
            <span className="text-indigo-500">{showMembrete ? '▲' : '▼'}</span>
          </button>
          {showMembrete && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 p-4">
              {[
                { k: 'profesional_nombre', label: 'Nombre y apellido', ph: 'María García' },
                { k: 'profesional_titulo', label: 'Título profesional', ph: 'Fonoaudiólogo' },
                { k: 'profesional_matricula', label: 'Matrícula (M.P.)', ph: '12345' },
                { k: 'profesional_telefono', label: 'Teléfono / WhatsApp', ph: '+54 9 ...' },
                { k: 'profesional_email', label: 'Email', ph: 'contacto@consultorio.com' },
                { k: 'profesional_instagram', label: 'Instagram / Red', ph: '@consultorio' },
                { k: 'profesional_direccion', label: 'Dirección / Consultorio', ph: 'Av. ...' },
                { k: 'profesional_logo_url', label: 'Logo (URL de imagen)', ph: 'https://...' },
              ].map(f => (
                <div key={f.k}>
                  <label className="text-xs font-semibold text-gray-700 dark:text-gray-300">{f.label}</label>
                  <input
                    value={profesional[f.k] || ''}
                    onChange={e => setProf(f.k, e.target.value)}
                    placeholder={f.ph}
                    className="mt-1 w-full px-3 py-2 bg-gray-50 dark:bg-gray-800/80 border border-gray-200 dark:border-gray-700 rounded-xl text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
              ))}
              <p className="md:col-span-2 text-[10px] text-gray-400">
                Estos datos aparecen en portada, encabezados y pie del PDF. Se guardan en este dispositivo.
              </p>
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="text-xs font-semibold text-gray-700 dark:text-gray-300">Paciente (sale en el PDF) *</label>
            <input
              value={nombrePaciente}
              onChange={e => setNombrePaciente(e.target.value)}
              placeholder={pacienteNombreClinico || 'Nombre y apellido del paciente'}
              className="mt-1 w-full px-3 py-2 bg-gray-50 dark:bg-gray-800/80 border border-gray-200 dark:border-gray-700 rounded-xl text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-gray-700 dark:text-gray-300">Fecha de inicio</label>
            <input
              type="date"
              value={fechaInicio}
              onChange={e => setFechaInicio(e.target.value)}
              className="mt-1 w-full px-3 py-2 bg-gray-50 dark:bg-gray-800/80 border border-gray-200 dark:border-gray-700 rounded-xl text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-gray-700 dark:text-gray-300">Título del Cuadernillo</label>
            <input
              value={titulo}
              onChange={e => setTitulo(e.target.value)}
              className="mt-1 w-full px-3 py-2 bg-gray-50 dark:bg-gray-800/80 border border-gray-200 dark:border-gray-700 rounded-xl text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
          <div>
            <label className="text-xs font-semibold text-gray-700 dark:text-gray-300">Número de Sesiones Planificadas</label>
            <input
              type="number"
              value={sesiones}
              onChange={e => setSesiones(parseInt(e.target.value) || 8)}
              min={1}
              max={30}
              className="mt-1 w-full px-3 py-2 bg-gray-50 dark:bg-gray-800/80 border border-gray-200 dark:border-gray-700 rounded-xl text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>
        </div>

        <div>
          <label className="text-xs font-semibold text-gray-700 dark:text-gray-300">Pautas Particulares y Observaciones Clínicas</label>
          <textarea
            value={notas}
            onChange={e => setNotas(e.target.value)}
            rows={3}
            placeholder="Indicaciones específicas para el paciente (p. ej., realizar la rutina SOVTE en agua 2 veces al día, suspender carraspeo, mantener hidratación de 2L/día)..."
            className="mt-1 w-full px-3 py-2 bg-gray-50 dark:bg-gray-800/80 border border-gray-200 dark:border-gray-700 rounded-xl text-xs font-medium text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />
        </div>

        <div className="flex justify-end pt-2">
          <button
            onClick={handleGenerate}
            disabled={generating || selectedExercises.length === 0}
            className="px-6 py-2.5 rounded-xl bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white font-semibold text-xs flex items-center gap-2 shadow-lg shadow-indigo-600/30 transition-all disabled:opacity-50"
          >
            {generating ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} />}
            {generating ? 'Compilando Cuadernillo PDF...' : 'Generar y Descargar Cuadernillo Clínico'}
          </button>
        </div>
      </div>

      {/* Modal galería de imágenes por ejercicio */}
      {imgPickerEx && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-black/60 backdrop-blur-sm">
          <div className="bg-white dark:bg-[#111827] rounded-3xl border border-gray-200 dark:border-white/10 w-full max-w-2xl shadow-2xl overflow-hidden max-h-[92dvh] overflow-y-auto">
            <div className="px-6 py-4 border-b border-gray-100 dark:border-white/10 flex items-center justify-between">
              <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                <ImageIcon size={16} className="text-indigo-500" /> Galería del ejercicio ({galeriaActual().length})
              </h3>
              <button onClick={() => setImgPickerEx(null)} className="p-2 rounded-xl text-gray-400 hover:text-gray-600 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-white/5">
                <X size={18} />
              </button>
            </div>
            <div className="p-6 space-y-4 text-xs">
              <p className="text-gray-500 dark:text-gray-400">
                Galería de <strong className="text-gray-800 dark:text-gray-200">{imgPickerEx}</strong>: subí varias imágenes en orden (guía por pasos) con su epígrafe. Salen apiladas en la tarjeta del PDF.
              </p>
              {imgMsg && (
                <p className="p-2.5 rounded-xl bg-indigo-500/10 border border-indigo-500/30 text-indigo-700 dark:text-indigo-300 font-semibold">{imgMsg}</p>
              )}
              <div className="flex items-center gap-2 flex-wrap">
                <label className="px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-bold flex items-center gap-2 cursor-pointer transition-all">
                  {subiendoImg ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
                  Subir imagen (PNG/JPG/WebP, máx 8 MB)
                  <input
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    className="hidden"
                    disabled={subiendoImg}
                    onChange={e => { subirImagenEjercicio(e.target.files?.[0]); e.target.value = ''; }}
                  />
                </label>
                {galeriaActual().length > 0 && (
                  <button
                    onClick={vaciarGaleria}
                    disabled={subiendoImg}
                    className="px-4 py-2.5 rounded-xl border border-red-300 dark:border-red-800 text-red-600 dark:text-red-400 font-bold flex items-center gap-2 hover:bg-red-50 dark:hover:bg-red-950/30 transition-all disabled:opacity-50"
                  >
                    <Trash2 size={14} /> Vaciar galería
                  </button>
                )}
              </div>
              {galeriaActual().length > 0 ? (
                <div className="space-y-2">
                  {[...galeriaActual()].sort((a, b) => a.orden - b.orden).map((g: any) => (
                    <div key={`${g.orden}-${g.storage_path}`} className="flex items-center gap-3 p-2.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30">
                      <img src={g.image_url} alt="" className="w-16 h-16 rounded-lg object-cover border border-emerald-500/30 shrink-0" />
                      <div className="flex-1 min-w-0">
                        <p className="font-bold text-emerald-700 dark:text-emerald-300">Paso {g.orden + 1}</p>
                        <input
                          defaultValue={g.epigrafe || ''}
                          key={`${imgPickerEx}-${g.orden}-${g.epigrafe || ''}`}
                          placeholder="Epígrafe (ej. Paso 1: …)"
                          onBlur={e => { if (e.target.value !== (g.epigrafe || '')) guardarEpigrafe(g.orden, e.target.value); }}
                          onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }}
                          className="mt-1 w-full px-2 py-1.5 bg-white dark:bg-white/5 border border-gray-200 dark:border-white/10 rounded-lg text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                        />
                      </div>
                      <div className="flex flex-col gap-1 shrink-0">
                        <div className="flex gap-1">
                          <button onClick={() => moverImagen(g.orden, -1)} disabled={subiendoImg} title="Subir orden" className="px-2 py-1 rounded-lg border border-gray-300 dark:border-white/10 font-bold hover:bg-gray-100 dark:hover:bg-white/5 disabled:opacity-40">↑</button>
                          <button onClick={() => moverImagen(g.orden, 1)} disabled={subiendoImg} title="Bajar orden" className="px-2 py-1 rounded-lg border border-gray-300 dark:border-white/10 font-bold hover:bg-gray-100 dark:hover:bg-white/5 disabled:opacity-40">↓</button>
                        </div>
                        <button onClick={() => quitarImagenPosicion(g.orden)} disabled={subiendoImg} title="Quitar esta imagen (borra el archivo)" className="px-2 py-1 rounded-lg border border-red-300 dark:border-red-800 text-red-600 dark:text-red-400 font-bold hover:bg-red-50 dark:hover:bg-red-950/30 disabled:opacity-40 flex items-center justify-center gap-1">
                          <Trash2 size={12} />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-gray-400">Sin imágenes: se usa el dibujo vectorial. Subí o elegí del banco.</p>
              )}
              <div>
                <p className="font-bold text-gray-700 dark:text-gray-300 mb-2">Banco compartido ({bancoArchivos.length}) — clic para agregar a la galería</p>
                {bancoArchivos.length === 0 ? (
                  <p className="text-gray-400">El banco está vacío: subí la primera imagen con el botón de arriba.</p>
                ) : (
                  <div className="grid grid-cols-3 sm:grid-cols-4 gap-2.5">
                    {bancoArchivos.map((a: any) => (
                      <div
                        key={a.path}
                        title={a.path}
                        className="rounded-xl overflow-hidden border border-gray-200 dark:border-white/10 bg-gray-50 dark:bg-white/5"
                      >
                        <button
                          onClick={() => asignarImagenBanco(a.path)}
                          disabled={subiendoImg}
                          className="block w-full hover:opacity-80 transition-all disabled:opacity-50"
                        >
                          <img src={a.url} alt={a.path} className="w-full h-20 object-cover" />
                        </button>
                        <div className="flex items-center justify-between px-1 py-1 gap-1">
                          <p className="text-[9px] text-gray-500 truncate flex-1">{a.path}</p>
                          <button
                            onClick={() => borrarArchivoBanco(a.path)}
                            disabled={subiendoImg}
                            title="Borrar archivo del banco"
                            className="text-red-400 hover:text-red-600 shrink-0 disabled:opacity-40"
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Modal envío por Email */}
      {showEmailModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-black/60 backdrop-blur-sm">
          <div className="bg-white dark:bg-[#111827] rounded-3xl border border-gray-200 dark:border-white/10 w-full max-w-lg shadow-2xl overflow-hidden max-h-[92dvh] overflow-y-auto">
            <div className="px-6 py-4 border-b border-gray-100 dark:border-white/10 flex items-center justify-between">
              <h3 className="font-bold text-sm text-gray-900 dark:text-white flex items-center gap-2">
                <Mail size={16} className="text-sky-500" /> Enviar cuadernillo por correo
              </h3>
              <button onClick={() => setShowEmailModal(false)} className="p-2 rounded-xl text-gray-400 hover:text-gray-600 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-white/5">
                <X size={18} />
              </button>
            </div>
            <div className="p-6 space-y-3 text-xs">
              <div>
                <label className="font-semibold text-gray-700 dark:text-gray-300 block mb-1">
                  Destinatario{pacienteEmail ? ` (${pacienteEmail})` : ' (sin correo registrado)'}
                </label>
                <textarea
                  value={emailBody}
                  onChange={e => setEmailBody(e.target.value)}
                  rows={8}
                  className="w-full px-3 py-2 bg-gray-50 dark:bg-white/5 border border-gray-200 dark:border-white/10 rounded-xl text-xs text-gray-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                />
              </div>
              <p className="text-[11px] text-amber-600 dark:text-amber-400 font-medium">
                Recordá adjuntar el PDF descargado al correo antes de enviarlo.
              </p>
              <div className="flex justify-end gap-2">
                <button
                  onClick={() => {
                    const su = encodeURIComponent(`Cuadernillo Terapéutico Vocal — ${pacienteNombre || ''}`.trim());
                    window.open(`https://mail.google.com/mail/?view=cm&to=${encodeURIComponent(pacienteEmail)}&su=${su}&body=${encodeURIComponent(emailBody)}`, '_blank');
                  }}
                  className="px-4 py-2 rounded-xl bg-red-500 hover:bg-red-400 text-white font-bold text-xs flex items-center gap-2"
                >
                  <Send size={14} /> Abrir Gmail
                </button>
                <button
                  onClick={() => {
                    const su = encodeURIComponent(`Cuadernillo Terapéutico Vocal — ${pacienteNombre || ''}`.trim());
                    window.location.href = `mailto:${encodeURIComponent(pacienteEmail)}?subject=${su}&body=${encodeURIComponent(emailBody)}`;
                  }}
                  className="px-4 py-2 rounded-xl bg-sky-600 hover:bg-sky-500 text-white font-bold text-xs flex items-center gap-2"
                >
                  <Mail size={14} /> App de correo
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
