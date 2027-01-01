import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Activity,
  Award,
  BarChart3,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Download,
  Eye,
  Filter,
  Flame,
  History,
  LogOut,
  Pencil,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  Trophy,
  Users,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import {
  deleteAdminShortlist,
  exportAdminShortlistCsv,
  exportAdminShortlistPreviewCsv,
  exportIncompleteStudentsCsv,
  getAdminOverview,
  getAdminShortlistDetail,
  getAdminStudentDetail,
  getMonthlyActivityTrend,
  listAdminShortlists,
  listAdminStudents,
  listIncompleteStudents,
  previewAdminShortlist,
  renameAdminShortlist,
  saveAdminShortlist,
} from '../api/admin';
import { Badge, Button, Card } from '../components/ui';

function resolveBackendOrigin() {
  const apiUrl = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';
  return apiUrl.replace(/\/api\/v1\/?$/, '');
}

function buildMediaUrl(relativePath) {
  if (!relativePath) return null;
  if (relativePath.startsWith('http://') || relativePath.startsWith('https://')) {
    return relativePath;
  }
  return `${resolveBackendOrigin()}${relativePath}`;
}

const MONTH_NAMES = [
  'January',
  'February',
  'March',
  'April',
  'May',
  'June',
  'July',
  'August',
  'September',
  'October',
  'November',
  'December',
];

function buildMonthRanges(daysInMonth) {
  const ranges = [
    { start: 1, end: 5 },
    { start: 6, end: 10 },
    { start: 11, end: 15 },
    { start: 16, end: 20 },
    { start: 21, end: 25 },
  ];
  if (daysInMonth > 25) {
    ranges.push({ start: 26, end: daysInMonth });
  }
  return ranges;
}

function formatCriteria(criteria = {}) {
  const tags = [];
  if (criteria.min_avg_score !== undefined) tags.push(`Avg Score >= ${criteria.min_avg_score}`);
  if (criteria.min_cgpa !== undefined) tags.push(`CGPA >= ${criteria.min_cgpa}`);
  if (criteria.min_twelfth_percentage !== undefined) tags.push(`12th >= ${criteria.min_twelfth_percentage}%`);
  if (criteria.min_tenth_percentage !== undefined) tags.push(`10th >= ${criteria.min_tenth_percentage}%`);
  if (criteria.no_active_backlogs) tags.push('No Active Backlogs');
  return tags;
}

export default function AdminDashboard() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const [activeTab, setActiveTab] = useState('overview');
  const [overview, setOverview] = useState(null);
  const [studentsData, setStudentsData] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [shortlists, setShortlists] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Selected student performance profile modal
  const [selectedStudentDetail, setSelectedStudentDetail] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState(null);

  // Overview analytics state (calendar month-to-month trend)
  const initialDate = new Date();
  const [trendYear, setTrendYear] = useState(initialDate.getFullYear());
  const [trendMonth, setTrendMonth] = useState(initialDate.getMonth() + 1);
  const [monthlyTrend, setMonthlyTrend] = useState(null);
  const [trendLoading, setTrendLoading] = useState(false);
  const [trendError, setTrendError] = useState(null);
  const [hoveredTrendPoint, setHoveredTrendPoint] = useState(null);
  const [incompleteModalOpen, setIncompleteModalOpen] = useState(false);
  const [incompleteStudents, setIncompleteStudents] = useState([]);
  const [incompleteLoading, setIncompleteLoading] = useState(false);
  const [incompleteError, setIncompleteError] = useState(null);
  const [exportingIncomplete, setExportingIncomplete] = useState(false);

  // Shortlisting checkbox toggles + values
  const [useAvgScore, setUseAvgScore] = useState(true);
  const [useCgpa, setUseCgpa] = useState(false);
  const [useTwelfth, setUseTwelfth] = useState(false);
  const [useTenth, setUseTenth] = useState(false);
  const [noActiveBacklogs, setNoActiveBacklogs] = useState(false);

  const [minAvgScore, setMinAvgScore] = useState('60');
  const [minCgpa, setMinCgpa] = useState('7.0');
  const [minTwelfth, setMinTwelfth] = useState('75');
  const [minTenth, setMinTenth] = useState('75');
  const [shortlistTitle, setShortlistTitle] = useState('');
  const [shortlistResult, setShortlistResult] = useState(null);
  const [shortlistLoading, setShortlistLoading] = useState(false);
  const [exportingPreview, setExportingPreview] = useState(false);
  const [shortlistNotice, setShortlistNotice] = useState(null);
  const [exportingId, setExportingId] = useState(null);

  // Saved shortlist detail / rename / delete state
  const [selectedShortlistDetail, setSelectedShortlistDetail] = useState(null);
  const [shortlistDetailLoading, setShortlistDetailLoading] = useState(false);
  const [shortlistDetailError, setShortlistDetailError] = useState(null);
  const [renamingId, setRenamingId] = useState(null);
  const [renameValue, setRenameValue] = useState('');
  const [mutatingShortlistId, setMutatingShortlistId] = useState(null);

  const loadOverviewAndHistory = useCallback(async () => {
    setError(null);
    try {
      const [ov, sl] = await Promise.all([
        getAdminOverview(),
        listAdminShortlists(),
      ]);
      setOverview(ov);
      setShortlists(sl?.shortlistings || []);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to load admin overview.');
    } finally {
      setLoading(false);
    }
  }, []);

  const loadStudents = useCallback(async (query = '') => {
    try {
      const res = await listAdminStudents(query);
      setStudentsData(res);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to load students.');
    }
  }, []);

  const loadMonthlyTrend = useCallback(async (year, month) => {
    setTrendLoading(true);
    setTrendError(null);
    try {
      const data = await getMonthlyActivityTrend(year, month);
      setMonthlyTrend(data);
    } catch (err) {
      setTrendError(
        err.response?.data?.detail || err.message || 'Failed to load monthly trend.'
      );
    } finally {
      setTrendLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOverviewAndHistory();
    loadStudents('');
  }, [loadOverviewAndHistory, loadStudents]);

  useEffect(() => {
    setHoveredTrendPoint(null);
    loadMonthlyTrend(trendYear, trendMonth);
  }, [loadMonthlyTrend, trendYear, trendMonth]);

  const handlePrevMonth = () => {
    if (trendMonth === 1) {
      setTrendYear((prev) => prev - 1);
      setTrendMonth(12);
    } else {
      setTrendMonth((prev) => prev - 1);
    }
  };

  const handleNextMonth = () => {
    if (trendMonth === 12) {
      setTrendYear((prev) => prev + 1);
      setTrendMonth(1);
    } else {
      setTrendMonth((prev) => prev + 1);
    }
  };

  const closeStudentModal = useCallback(() => {
    setSelectedStudentDetail(null);
    setDetailError(null);
    setDetailLoading(false);
  }, []);

  const closeShortlistDetailModal = useCallback(() => {
    setSelectedShortlistDetail(null);
    setShortlistDetailError(null);
    setShortlistDetailLoading(false);
  }, []);

  const closeIncompleteModal = useCallback(() => {
    setIncompleteModalOpen(false);
    setIncompleteError(null);
    setIncompleteLoading(false);
  }, []);

  useEffect(() => {
    const anyModalOpen =
      detailLoading ||
      selectedStudentDetail ||
      detailError ||
      shortlistDetailLoading ||
      selectedShortlistDetail ||
      shortlistDetailError ||
      incompleteModalOpen;
    if (!anyModalOpen) return undefined;

    const handleKeyDown = (event) => {
      if (event.key !== 'Escape') return;
      if (detailLoading || selectedStudentDetail || detailError) {
        closeStudentModal();
      } else if (shortlistDetailLoading || selectedShortlistDetail || shortlistDetailError) {
        closeShortlistDetailModal();
      } else if (incompleteModalOpen) {
        closeIncompleteModal();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [
    detailLoading,
    selectedStudentDetail,
    detailError,
    shortlistDetailLoading,
    selectedShortlistDetail,
    shortlistDetailError,
    incompleteModalOpen,
    closeStudentModal,
    closeShortlistDetailModal,
    closeIncompleteModal,
  ]);

  const handleOpenStudent = async (studentId) => {
    setDetailLoading(true);
    setDetailError(null);
    setSelectedStudentDetail(null);
    try {
      const detail = await getAdminStudentDetail(studentId);
      setSelectedStudentDetail(detail);
    } catch (err) {
      setDetailError(err.response?.data?.detail || err.message || 'Could not load student profile.');
    } finally {
      setDetailLoading(false);
    }
  };

  const handleOpenIncompleteModal = async () => {
    setIncompleteModalOpen(true);
    setIncompleteLoading(true);
    setIncompleteError(null);
    try {
      const res = await listIncompleteStudents();
      setIncompleteStudents(res?.students || []);
    } catch (err) {
      setIncompleteError(
        err.response?.data?.detail || err.message || 'Failed to load incomplete profiles.'
      );
    } finally {
      setIncompleteLoading(false);
    }
  };

  const handleExportIncomplete = async () => {
    setExportingIncomplete(true);
    setError(null);
    try {
      await exportIncompleteStudentsCsv();
    } catch (err) {
      setError(
        err.response?.data?.detail || err.message || 'Failed to export incomplete profiles CSV.'
      );
    } finally {
      setExportingIncomplete(false);
    }
  };

  const buildShortlistPayload = () => {
    const payload = {
      no_active_backlogs: noActiveBacklogs,
    };
    if (shortlistTitle.trim()) payload.title = shortlistTitle.trim();
    if (useAvgScore && minAvgScore !== '') payload.min_avg_score = Number(minAvgScore);
    if (useCgpa && minCgpa !== '') payload.min_cgpa = Number(minCgpa);
    if (useTwelfth && minTwelfth !== '') payload.min_twelfth_percentage = Number(minTwelfth);
    if (useTenth && minTenth !== '') payload.min_tenth_percentage = Number(minTenth);
    return payload;
  };

  const handlePreviewShortlist = async () => {
    setShortlistLoading(true);
    setShortlistNotice(null);
    setError(null);
    try {
      const res = await previewAdminShortlist(buildShortlistPayload());
      setShortlistResult(res);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Filter preview failed.');
    } finally {
      setShortlistLoading(false);
    }
  };

  const handleExportPreviewCsv = async () => {
    setExportingPreview(true);
    setError(null);
    try {
      const payload = buildShortlistPayload();
      await exportAdminShortlistPreviewCsv(payload, shortlistTitle.trim() || 'shortlist_preview');
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to export shortlist preview CSV.');
    } finally {
      setExportingPreview(false);
    }
  };

  const handleSaveShortlist = async () => {
    if (!shortlistTitle.trim()) {
      setError('Shortlist Title is required before saving.');
      return;
    }

    setShortlistLoading(true);
    setShortlistNotice(null);
    setError(null);
    try {
      const res = await saveAdminShortlist(buildShortlistPayload());
      setShortlistResult({
        matched_count: res.shortlisting.matched_count,
        criteria_json: res.shortlisting.criteria_json,
        students: res.students,
      });
      setShortlistNotice(`Saved "${res.shortlisting.title}" (${res.shortlisting.matched_count} students matched).`);
      setShortlistTitle('');
      await loadOverviewAndHistory();
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to save shortlist.');
    } finally {
      setShortlistLoading(false);
    }
  };

  const handleExportCsv = async (item) => {
    setExportingId(item.id);
    setError(null);
    try {
      await exportAdminShortlistCsv(item.id, item.title);
      await loadOverviewAndHistory();
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to export CSV.');
    } finally {
      setExportingId(null);
    }
  };

  const handleOpenShortlistDetail = async (shortlistId) => {
    setShortlistDetailLoading(true);
    setShortlistDetailError(null);
    setSelectedShortlistDetail(null);
    try {
      const detail = await getAdminShortlistDetail(shortlistId);
      setSelectedShortlistDetail(detail);
    } catch (err) {
      setShortlistDetailError(
        err.response?.data?.detail || err.message || 'Failed to load shortlist details.'
      );
    } finally {
      setShortlistDetailLoading(false);
    }
  };

  const handleStartRename = (item) => {
    setRenamingId(item.id);
    setRenameValue(item.title);
    setError(null);
  };

  const handleSaveRename = async (shortlistId) => {
    const trimmed = renameValue.trim();
    if (!trimmed) {
      setError('Shortlist Title cannot be empty.');
      return;
    }

    setMutatingShortlistId(shortlistId);
    setError(null);
    try {
      await renameAdminShortlist(shortlistId, trimmed);
      setRenamingId(null);
      setRenameValue('');
      await loadOverviewAndHistory();
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to rename shortlist.');
    } finally {
      setMutatingShortlistId(null);
    }
  };

  const handleDeleteShortlist = async (item) => {
    const confirmed = window.confirm(`Delete saved shortlist "${item.title}"?`);
    if (!confirmed) return;

    setMutatingShortlistId(item.id);
    setError(null);
    try {
      await deleteAdminShortlist(item.id);
      if (selectedShortlistDetail?.shortlisting?.id === item.id) {
        closeShortlistDetailModal();
      }
      await loadOverviewAndHistory();
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to delete shortlist.');
    } finally {
      setMutatingShortlistId(null);
    }
  };

  const handleLogout = () => {
    logout();
    navigate('/admin/login', { replace: true });
  };

  const tabs = [
    { id: 'overview', label: 'Overview', icon: BarChart3 },
    { id: 'students', label: 'Student Details', icon: Users },
    { id: 'shortlist', label: 'Shortlisting', icon: Filter },
    { id: 'history', label: 'All History', icon: History },
  ];

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-[#090B0F] text-slate-800 dark:text-slate-200">
      {/* Admin Top Bar */}
      <header className="sticky top-0 z-30 border-b border-slate-200/80 dark:border-[#1E2433] bg-white/90 dark:bg-[#0D1017]/90 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-14 flex items-center justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-indigo-600 text-white flex items-center justify-center shadow-xs">
              <ShieldCheck className="w-4 h-4" />
            </div>
            <div>
              <p className="text-sm font-bold text-slate-900 dark:text-white leading-tight">
                IntervAI Admin
              </p>
              <p className="text-[10px] text-slate-500 dark:text-slate-400 leading-tight">
                {user?.email}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={handleLogout}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-[#222838] text-xs font-semibold text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-500/10 cursor-pointer"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span>Sign Out</span>
          </button>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">
        {/* Tabs */}
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-200/80 dark:border-[#1E2433] pb-3">
          {tabs.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-semibold transition-colors cursor-pointer ${
                activeTab === id
                  ? 'bg-indigo-600 text-white shadow-2xs'
                  : 'bg-white dark:bg-[#11141C] border border-slate-200 dark:border-[#222838] text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#1A202E]'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              <span>{label}</span>
            </button>
          ))}
        </div>

        {error && (
          <div className="rounded-xl border border-rose-200 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-500/10 px-4 py-3 text-xs font-semibold text-rose-700 dark:text-rose-300">
            {error}
          </div>
        )}

        {/* ========================= OVERVIEW TAB ========================= */}
        {activeTab === 'overview' && (() => {
          const trendPoints = monthlyTrend?.points || [];
          const daysInMonth =
            monthlyTrend?.days_in_month ||
            new Date(trendYear, trendMonth, 0).getDate();
          const monthLabel =
            monthlyTrend?.month_label ||
            `${MONTH_NAMES[trendMonth - 1]} ${trendYear}`;
          const availableYears = Array.from(
            new Set([
              ...(monthlyTrend?.available_years || []),
              trendYear - 1,
              trendYear,
              new Date().getFullYear(),
            ])
          ).sort((a, b) => a - b);
          const monthRanges = buildMonthRanges(daysInMonth);

          const trendCounts = trendPoints.map((pt) => pt.interview_count || 0);
          const rawMaxTrend = Math.max(0, ...trendCounts);
          const yAxisMax = Math.max(4, Math.ceil(rawMaxTrend / 2) * 2);
          const yTicks = [0, Math.round(yAxisMax / 2), yAxisMax];
          const totalSessionsInMonth =
            monthlyTrend?.total_student_days ??
            trendCounts.reduce((sum, n) => sum + n, 0);

          let peakIndex = 0;
          for (let i = 1; i < trendPoints.length; i += 1) {
            if ((trendPoints[i].interview_count || 0) > (trendPoints[peakIndex].interview_count || 0)) {
              peakIndex = i;
            }
          }
          const peakPoint = trendPoints.length > 0 ? trendPoints[peakIndex] : null;

          // SVG coordinate layout (viewBox 660 x 235)
          const chartW = 660;
          const chartH = 235;
          const padL = 44;
          const padR = 20;
          const padT = 28;
          const padB = 42;
          const plotW = chartW - padL - padR;
          const plotH = chartH - padT - padB;
          const pointCoords = trendPoints.map((pt, idx) => {
            const x =
              trendPoints.length > 1
                ? padL + (idx / (trendPoints.length - 1)) * plotW
                : padL + plotW / 2;
            const value = pt.interview_count || 0;
            const y = padT + plotH - (value / yAxisMax) * plotH;
            return { x, y, value, point: pt, day: idx + 1 };
          });
          const linePath = pointCoords
            .map((c, idx) => `${idx === 0 ? 'M' : 'L'} ${c.x.toFixed(1)} ${c.y.toFixed(1)}`)
            .join(' ');
          const areaPath =
            pointCoords.length > 0
              ? `${linePath} L ${pointCoords[pointCoords.length - 1].x.toFixed(1)} ${(padT + plotH).toFixed(1)} L ${pointCoords[0].x.toFixed(1)} ${(padT + plotH).toFixed(1)} Z`
              : '';

          const handleSvgMouseMove = (event) => {
            if (pointCoords.length === 0) return;
            const rect = event.currentTarget.getBoundingClientRect();
            if (!rect.width) return;
            const svgX = ((event.clientX - rect.left) / rect.width) * chartW;
            const ratio = (svgX - padL) / plotW;
            const rawIndex = Math.round(ratio * (pointCoords.length - 1));
            const clampedIndex = Math.max(0, Math.min(pointCoords.length - 1, rawIndex));
            setHoveredTrendPoint(pointCoords[clampedIndex].point);
          };

          const hoveredCoord = hoveredTrendPoint
            ? pointCoords.find((c) => c.point.date === hoveredTrendPoint.date) || null
            : null;
          const scoreBuckets = overview?.score_distribution || [];
          const scoredStudentCount = scoreBuckets.reduce(
            (sum, b) => sum + (b.count || 0),
            0
          );
          const maxBucketCount = Math.max(
            1,
            ...scoreBuckets.map((b) => b.count || 0)
          );
          const profileCompletion = overview?.profile_completion || {
            completed_students: 0,
            incomplete_students: 0,
            completion_percentage: 0,
          };
          const placement = overview?.placement_readiness || {
            total_students: overview?.total_users || 0,
            placement_ready_students: 0,
            placement_ready_percentage: 0,
            criteria_description: '',
          };
          const knowledgeGaps = overview?.common_knowledge_gaps || [];
          const bucketColors = [
            'bg-rose-500',
            'bg-orange-500',
            'bg-amber-500',
            'bg-indigo-500',
            'bg-cyan-500',
            'bg-emerald-500',
          ];

          return (
            <div className="space-y-6">
              {/* Top 4 KPI Cards */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                <Card className="p-4 space-y-1.5">
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
                    <span>Total Students</span>
                    <Users className="w-4 h-4 text-indigo-500" />
                  </div>
                  <p className="text-2xl font-bold text-slate-900 dark:text-white">
                    {loading ? '—' : overview?.total_users ?? 0}
                  </p>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400">
                    Registered student accounts
                  </p>
                </Card>

                <Card className="p-4 space-y-1.5">
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
                    <span>Active Students</span>
                    <Activity className="w-4 h-4 text-emerald-500" />
                  </div>
                  <p className="text-2xl font-bold text-slate-900 dark:text-white">
                    {loading ? '—' : overview?.active_users ?? 0}
                  </p>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400">
                    Last 7 days ({overview?.daily_users ?? 0} active today)
                  </p>
                </Card>

                <Card className="p-4 space-y-1.5">
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
                    <span>Average Interview Score</span>
                    <Award className="w-4 h-4 text-amber-500" />
                  </div>
                  <p className="text-2xl font-bold text-slate-900 dark:text-white">
                    {loading
                      ? '—'
                      : overview?.avg_score !== null && overview?.avg_score !== undefined
                      ? `${overview.avg_score} / 100`
                      : '—'}
                  </p>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400">
                    Across scored student interviews
                  </p>
                </Card>

                <Card className="p-4 space-y-1.5">
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
                    <span>Completed Interviews</span>
                    <Sparkles className="w-4 h-4 text-cyan-500" />
                  </div>
                  <p className="text-2xl font-bold text-slate-900 dark:text-white">
                    {loading ? '—' : overview?.total_completed_interviews ?? 0}
                  </p>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400">
                    Evaluated student sessions
                  </p>
                </Card>
              </div>

              {/* Row 2: Activity Trend + Score Distribution */}
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                <Card className="p-5 space-y-4 lg:col-span-2">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    {/* Top-left month & year selector */}
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          onClick={handlePrevMonth}
                          aria-label="Previous month"
                          className="p-1.5 rounded-lg border border-slate-200 dark:border-[#222838] bg-white dark:bg-[#141822] text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#1A202E] cursor-pointer"
                        >
                          <ChevronLeft className="w-3.5 h-3.5" />
                        </button>
                        <select
                          aria-label="Select month"
                          value={trendMonth}
                          onChange={(e) => setTrendMonth(Number(e.target.value))}
                          className="px-2.5 py-1 rounded-lg border border-slate-200 dark:border-[#222838] bg-white dark:bg-[#141822] text-xs font-semibold text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500 cursor-pointer"
                        >
                          {MONTH_NAMES.map((name, idx) => (
                            <option key={name} value={idx + 1}>
                              {name}
                            </option>
                          ))}
                        </select>
                        <select
                          aria-label="Select year"
                          value={trendYear}
                          onChange={(e) => setTrendYear(Number(e.target.value))}
                          className="px-2.5 py-1 rounded-lg border border-slate-200 dark:border-[#222838] bg-white dark:bg-[#141822] text-xs font-semibold text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500 cursor-pointer"
                        >
                          {availableYears.map((yr) => (
                            <option key={yr} value={yr}>
                              {yr}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={handleNextMonth}
                          aria-label="Next month"
                          className="p-1.5 rounded-lg border border-slate-200 dark:border-[#222838] bg-white dark:bg-[#141822] text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-[#1A202E] cursor-pointer"
                        >
                          <ChevronRight className="w-3.5 h-3.5" />
                        </button>
                      </div>
                      <div>
                        <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                          Student Activity Trend — {monthLabel}
                        </h2>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                          No. of students who started an interview session ({daysInMonth} days)
                        </p>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 text-[11px]">
                      {peakPoint && (peakPoint.interview_count || 0) > 0 && (
                        <span className="px-2.5 py-1 rounded-full bg-indigo-50 dark:bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 font-semibold">
                          Peak: {peakPoint.interview_count} ({String(peakPoint.date).slice(5)})
                        </span>
                      )}
                      <span className="px-2.5 py-1 rounded-full bg-slate-100 dark:bg-[#1A202E] text-slate-700 dark:text-slate-300 font-semibold">
                        Total: {totalSessionsInMonth}
                      </span>
                    </div>
                  </div>

                  {hoveredTrendPoint ? (
                    <div className="flex flex-wrap items-center gap-3 text-[11px] px-3 py-1.5 rounded-lg bg-indigo-50 dark:bg-indigo-500/15 text-indigo-900 dark:text-indigo-100">
                      <span className="font-bold">{hoveredTrendPoint.date}</span>
                      <span>
                        No. of students started session:{' '}
                        <strong>{hoveredTrendPoint.interview_count || 0}</strong>
                      </span>
                      <span className="text-indigo-700/80 dark:text-indigo-300/80">
                        ({hoveredTrendPoint.active_students || 0} total active)
                      </span>
                    </div>
                  ) : (
                    <div className="text-[11px] px-3 py-1.5 rounded-lg bg-slate-50 dark:bg-[#141822]/60 text-slate-500 dark:text-slate-400">
                      Point anywhere on the graph to see the exact date and students who started a session.
                    </div>
                  )}

                  {trendError ? (
                    <div className="rounded-xl border border-rose-200 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-500/10 px-4 py-3 text-xs font-semibold text-rose-700 dark:text-rose-300">
                      {trendError}
                    </div>
                  ) : trendLoading && trendPoints.length === 0 ? (
                    <p className="text-xs text-slate-500 dark:text-slate-400 py-10 text-center">
                      Loading {monthLabel} activity...
                    </p>
                  ) : trendPoints.length === 0 ? (
                    <p className="text-xs text-slate-500 dark:text-slate-400 py-10 text-center">
                      No session activity data for {monthLabel}.
                    </p>
                  ) : (
                    <div className="w-full overflow-x-auto">
                      <svg
                        viewBox={`0 0 ${chartW} ${chartH}`}
                        className="w-full h-60 min-w-[440px] select-none cursor-crosshair"
                        role="img"
                        aria-label={`Monthly line graph for ${monthLabel} showing students starting an interview session`}
                        onMouseMove={handleSvgMouseMove}
                        onMouseLeave={() => setHoveredTrendPoint(null)}
                      >
                        <defs>
                          <linearGradient id="sessionTrendFill" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#6366f1" stopOpacity="0.28" />
                            <stop offset="100%" stopColor="#6366f1" stopOpacity="0.02" />
                          </linearGradient>
                        </defs>

                        {/* 5-day bucket vertical separators */}
                        {monthRanges.slice(0, -1).map((range) => {
                          const endIdx = range.end - 1;
                          const boundaryCoord = pointCoords[endIdx];
                          if (!boundaryCoord) return null;
                          return (
                            <line
                              key={`sep-${range.end}`}
                              x1={boundaryCoord.x}
                              y1={padT}
                              x2={boundaryCoord.x}
                              y2={padT + plotH}
                              stroke="currentColor"
                              strokeDasharray="2 4"
                              className="text-slate-200 dark:text-[#1E2433]"
                            />
                          );
                        })}

                        {/* Horizontal gridlines + Y-axis tick labels */}
                        {yTicks.map((tick) => {
                          const y = padT + plotH - (tick / yAxisMax) * plotH;
                          return (
                            <g key={tick}>
                              <line
                                x1={padL}
                                y1={y}
                                x2={chartW - padR}
                                y2={y}
                                stroke="currentColor"
                                strokeDasharray={tick === 0 ? undefined : '4 4'}
                                className={
                                  tick === 0
                                    ? 'text-slate-300 dark:text-[#2A3245]'
                                    : 'text-slate-200 dark:text-[#1E2433]'
                                }
                              />
                              <text
                                x={padL - 8}
                                y={y + 3.5}
                                textAnchor="end"
                                className="fill-slate-500 dark:fill-slate-400 text-[10px]"
                              >
                                {tick}
                              </text>
                            </g>
                          );
                        })}

                        {/* Y-axis label */}
                        <text
                          x={13}
                          y={padT + plotH / 2}
                          textAnchor="middle"
                          transform={`rotate(-90 13 ${padT + plotH / 2})`}
                          className="fill-slate-400 dark:fill-slate-500 text-[9px] font-medium"
                        >
                          Students
                        </text>

                        {/* Area fill + primary trend line */}
                        <path d={areaPath} fill="url(#sessionTrendFill)" />
                        <path
                          d={linePath}
                          fill="none"
                          stroke="#6366f1"
                          strokeWidth="2.25"
                          strokeLinejoin="round"
                          strokeLinecap="round"
                        />

                        {/* 5-day interval range labels (5/5/5/5/5/5 or 5/5/5/5/5/6) */}
                        {monthRanges.map((range) => {
                          const startCoord = pointCoords[range.start - 1];
                          const endCoord = pointCoords[range.end - 1];
                          if (!startCoord || !endCoord) return null;
                          const centerX = (startCoord.x + endCoord.x) / 2;
                          return (
                            <text
                              key={`${range.start}-${range.end}`}
                              x={centerX}
                              y={chartH - 18}
                              textAnchor="middle"
                              className="fill-slate-500 dark:fill-slate-400 text-[10px] font-medium"
                            >
                              {range.start}–{range.end}
                            </text>
                          );
                        })}
                        <text
                          x={padL + plotW / 2}
                          y={chartH - 4}
                          textAnchor="middle"
                          className="fill-slate-400 dark:fill-slate-500 text-[9px]"
                        >
                          Day of {monthLabel}
                        </text>

                        {/* Highlight peak focal point */}
                        {pointCoords[peakIndex] && pointCoords[peakIndex].value > 0 && (
                          <g>
                            <circle
                              cx={pointCoords[peakIndex].x}
                              cy={pointCoords[peakIndex].y}
                              r="5"
                              fill="#4f46e5"
                              stroke="#ffffff"
                              strokeWidth="2"
                            />
                            <text
                              x={pointCoords[peakIndex].x}
                              y={Math.max(12, pointCoords[peakIndex].y - 9)}
                              textAnchor="middle"
                              className="fill-indigo-600 dark:fill-indigo-300 text-[9px] font-bold"
                            >
                              Peak ({pointCoords[peakIndex].value})
                            </text>
                          </g>
                        )}

                        {/* Subtle data dots */}
                        {pointCoords.map((coord) => (
                          <circle
                            key={coord.point.date}
                            cx={coord.x}
                            cy={coord.y}
                            r="2.2"
                            fill="#818cf8"
                            opacity="0.7"
                          />
                        ))}

                        {/* Active crosshair + floating coordinate tooltip */}
                        {hoveredCoord && (() => {
                          const tipW = 148;
                          const tipH = 38;
                          const tipX =
                            hoveredCoord.x + tipW + 12 > chartW - padR
                              ? hoveredCoord.x - tipW - 10
                              : hoveredCoord.x + 10;
                          const tipY = Math.max(
                            padT,
                            Math.min(padT + plotH - tipH, hoveredCoord.y - tipH / 2)
                          );
                          return (
                            <g pointerEvents="none">
                              <line
                                x1={hoveredCoord.x}
                                y1={padT}
                                x2={hoveredCoord.x}
                                y2={padT + plotH}
                                stroke="#6366f1"
                                strokeDasharray="3 3"
                                strokeOpacity="0.75"
                              />
                              <circle
                                cx={hoveredCoord.x}
                                cy={hoveredCoord.y}
                                r="5.5"
                                fill="#6366f1"
                                stroke="#ffffff"
                                strokeWidth="2"
                              />
                              <rect
                                x={tipX}
                                y={tipY}
                                width={tipW}
                                height={tipH}
                                rx="6"
                                fill="#0f172a"
                                opacity="0.92"
                              />
                              <text
                                x={tipX + 8}
                                y={tipY + 14}
                                className="fill-slate-300 text-[9px] font-medium"
                              >
                                {hoveredCoord.point.date}
                              </text>
                              <text
                                x={tipX + 8}
                                y={tipY + 28}
                                className="fill-white text-[10px] font-bold"
                              >
                                Started session: {hoveredCoord.value}
                              </text>
                            </g>
                          );
                        })()}
                      </svg>
                    </div>
                  )}
                </Card>

                <Card className="p-5 space-y-4">
                  <div>
                    <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                      Interview Score Distribution
                    </h2>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                      {scoredStudentCount} {scoredStudentCount === 1 ? 'student' : 'students'} by average score
                    </p>
                  </div>

                  {scoreBuckets.length === 0 ? (
                    <p className="text-xs text-slate-500 dark:text-slate-400 py-8 text-center">
                      No scored students yet.
                    </p>
                  ) : (
                    <div className="space-y-3">
                      {scoreBuckets.map((bucket, idx) => {
                        const widthPct =
                          bucket.count > 0
                            ? Math.max(6, Math.round((bucket.count / maxBucketCount) * 100))
                            : 0;
                        return (
                          <div key={bucket.label} className="space-y-1">
                            <div className="flex items-center justify-between text-xs">
                              <span className="font-semibold text-slate-700 dark:text-slate-300">
                                {bucket.label}
                              </span>
                              <span className="text-slate-500 dark:text-slate-400">
                                <strong className="text-slate-900 dark:text-white">
                                  {bucket.count}
                                </strong>{' '}
                                {bucket.count === 1 ? 'student' : 'students'} ({bucket.percentage}%)
                              </span>
                            </div>
                            <div className="w-full h-2.5 rounded-full bg-slate-100 dark:bg-[#1A202E] overflow-hidden">
                              <div
                                className={`h-full rounded-full transition-all ${
                                  bucketColors[idx] || 'bg-indigo-500'
                                }`}
                                style={{ width: `${widthPct}%` }}
                              />
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </Card>
              </div>

              {/* Row 3: Profile Completion + Placement Readiness */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <Card className="p-5 space-y-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                        Profile Completion
                      </h2>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        {profileCompletion.completed_students} completed •{' '}
                        {profileCompletion.incomplete_students} incomplete
                      </p>
                    </div>
                    <span className="text-xl font-bold text-indigo-600 dark:text-indigo-400">
                      {profileCompletion.completion_percentage}%
                    </span>
                  </div>

                  <div className="w-full h-3 rounded-full bg-slate-100 dark:bg-[#1A202E] overflow-hidden">
                    <div
                      className="h-full rounded-full bg-emerald-500 transition-all"
                      style={{
                        width: `${Math.min(100, Math.max(0, profileCompletion.completion_percentage || 0))}%`,
                      }}
                    />
                  </div>

                  <div className="flex flex-wrap gap-2 pt-1">
                    <Button
                      variant="outline"
                      size="sm"
                      iconLeft={Users}
                      onClick={handleOpenIncompleteModal}
                    >
                      View Incomplete ({profileCompletion.incomplete_students})
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      iconLeft={Download}
                      disabled={
                        exportingIncomplete || profileCompletion.incomplete_students === 0
                      }
                      onClick={handleExportIncomplete}
                    >
                      {exportingIncomplete ? 'Exporting...' : 'Export Incomplete CSV'}
                    </Button>
                  </div>
                </Card>

                <Card className="p-5 space-y-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                        Students vs Placement-Ready
                      </h2>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        {placement.criteria_description ||
                          'Completed profile, 0 active backlogs, CGPA ≥ 7.0, ≥ 1 interview, Avg Score ≥ 70.'}
                      </p>
                    </div>
                    <span className="text-xl font-bold text-emerald-600 dark:text-emerald-400">
                      {placement.placement_ready_percentage}%
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-3 text-xs">
                    <div className="p-3 rounded-xl bg-slate-50 dark:bg-[#141822]">
                      <p className="text-slate-500 dark:text-slate-400">Total Students</p>
                      <p className="text-lg font-bold text-slate-900 dark:text-white">
                        {placement.total_students}
                      </p>
                    </div>
                    <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-500/10">
                      <p className="text-emerald-700 dark:text-emerald-300">Placement-Ready</p>
                      <p className="text-lg font-bold text-emerald-700 dark:text-emerald-300">
                        {placement.placement_ready_students}
                      </p>
                    </div>
                  </div>

                  <div className="w-full h-3 rounded-full bg-slate-100 dark:bg-[#1A202E] overflow-hidden">
                    <div
                      className="h-full rounded-full bg-emerald-500 transition-all"
                      style={{
                        width: `${Math.min(100, Math.max(0, placement.placement_ready_percentage || 0))}%`,
                      }}
                    />
                  </div>
                </Card>
              </div>

              {/* Row 4: Common Knowledge Gaps */}
              <Card className="p-5 space-y-4">
                <div>
                  <h2 className="text-sm font-bold text-slate-900 dark:text-white">
                    Common Knowledge Gaps
                  </h2>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400">
                    Open and in-progress concepts ranked by percentage of students (descending)
                  </p>
                </div>

                {knowledgeGaps.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400 py-4 text-center">
                    No open knowledge gaps recorded across students yet.
                  </p>
                ) : (
                  <div className="space-y-3">
                    {knowledgeGaps.map((gap) => (
                      <div key={`${gap.subtopic_key}-${gap.skill_name || 'all'}`} className="space-y-1">
                        <div className="flex items-center justify-between gap-2 text-xs">
                          <div className="truncate">
                            <span className="font-semibold text-slate-900 dark:text-white">
                              {gap.subtopic_display}
                            </span>
                            {gap.skill_name && (
                              <span className="ml-2 text-[11px] text-slate-500 dark:text-slate-400">
                                {gap.skill_name}
                              </span>
                            )}
                          </div>
                          <span className="flex-shrink-0 text-slate-600 dark:text-slate-300">
                            <strong>{gap.percentage}%</strong>{' '}
                            <span className="text-[11px] text-slate-500 dark:text-slate-400">
                              ({gap.student_count}{' '}
                              {gap.student_count === 1 ? 'student' : 'students'})
                            </span>
                          </span>
                        </div>
                        <div className="w-full h-2.5 rounded-full bg-slate-100 dark:bg-[#1A202E] overflow-hidden">
                          <div
                            className="h-full rounded-full bg-indigo-500 transition-all"
                            style={{ width: `${Math.min(100, Math.max(4, gap.percentage))}%` }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>

              {/* Recent Shortlistings */}
              <Card className="p-5 space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-base font-bold text-slate-900 dark:text-white">
                    Recent Shortlistings
                  </h2>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setActiveTab('history')}
                  >
                    View All History
                  </Button>
                </div>

                {(overview?.recent_shortlistings || []).length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400 py-4 text-center">
                    No shortlistings saved yet. Open the Shortlisting tab to filter and save students.
                  </p>
                ) : (
                  <div className="divide-y divide-slate-200/80 dark:divide-[#1E2433]">
                    {overview.recent_shortlistings.slice(0, 4).map((item) => (
                      <div
                        key={item.id}
                        className="py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2"
                      >
                        <div className="space-y-1">
                          <button
                            type="button"
                            onClick={() => handleOpenShortlistDetail(item.id)}
                            className="text-sm font-semibold text-slate-900 dark:text-white hover:text-indigo-600 dark:hover:text-indigo-400 text-left cursor-pointer"
                          >
                            {item.title}
                          </button>
                          <div className="flex flex-wrap gap-1.5">
                            {formatCriteria(item.criteria_json).map((tag) => (
                              <Badge key={tag} variant="neutral" size="sm">
                                {tag}
                              </Badge>
                            ))}
                          </div>
                        </div>
                        <div className="flex items-center gap-3 flex-shrink-0">
                          <div className="text-right">
                            <p className="text-sm font-bold text-indigo-600 dark:text-indigo-400">
                              {item.matched_count} matched
                            </p>
                            <p className="text-[11px] text-slate-500 dark:text-slate-400">
                              {new Date(item.created_at).toLocaleDateString()}
                            </p>
                          </div>
                          <Button
                            variant="outline"
                            size="sm"
                            iconLeft={Eye}
                            onClick={() => handleOpenShortlistDetail(item.id)}
                          >
                            View
                          </Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </div>
          );
        })()}

        {/* ========================= STUDENT DETAILS TAB ========================= */}
        {activeTab === 'students' && (
          <div className="space-y-6">
            {/* Leaderboards */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <Card className="p-4 space-y-1.5">
                <div className="flex items-center gap-2 text-xs font-bold text-indigo-600 dark:text-indigo-400">
                  <Trophy className="w-4 h-4" />
                  <span>Top Performer</span>
                </div>
                <p className="text-base font-bold text-slate-900 dark:text-white truncate">
                  {studentsData?.top_performer?.full_name || 'No interviews yet'}
                </p>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {studentsData?.top_performer?.avg_score !== null &&
                  studentsData?.top_performer?.avg_score !== undefined
                    ? `Avg Score: ${studentsData.top_performer.avg_score} / 100`
                    : '—'}
                </p>
              </Card>

              <Card className="p-4 space-y-1.5">
                <div className="flex items-center gap-2 text-xs font-bold text-amber-600 dark:text-amber-400">
                  <Flame className="w-4 h-4" />
                  <span>Top Streak</span>
                </div>
                <p className="text-base font-bold text-slate-900 dark:text-white truncate">
                  {studentsData?.top_streak?.full_name || '—'}
                </p>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {studentsData?.top_streak?.current_streak ?? 0} day streak
                </p>
              </Card>

              <Card className="p-4 space-y-1.5">
                <div className="flex items-center gap-2 text-xs font-bold text-emerald-600 dark:text-emerald-400">
                  <Sparkles className="w-4 h-4" />
                  <span>Highest EXP</span>
                </div>
                <p className="text-base font-bold text-slate-900 dark:text-white truncate">
                  {studentsData?.top_exp?.full_name || '—'}
                </p>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {(studentsData?.top_exp?.exp_balance ?? 0).toLocaleString()} EXP
                </p>
              </Card>
            </div>

            {/* Search bar */}
            <Card className="p-4">
              <div className="flex flex-col sm:flex-row gap-2.5">
                <div className="relative flex-1">
                  <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') loadStudents(searchQuery);
                    }}
                    placeholder="Search student by name, email, or reg number..."
                    className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-200 dark:border-[#222838] bg-slate-50 dark:bg-[#0D1017] text-xs text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => loadStudents(searchQuery)}
                >
                  Search
                </Button>
              </div>
            </Card>

            {/* Students Table */}
            <Card className="overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-100/80 dark:bg-[#141822] text-slate-500 dark:text-slate-400 uppercase tracking-wider text-[10px]">
                    <tr>
                      <th className="px-4 py-3">Student</th>
                      <th className="px-4 py-3">Reg Number</th>
                      <th className="px-4 py-3">CGPA</th>
                      <th className="px-4 py-3">Interviews</th>
                      <th className="px-4 py-3">Avg Score</th>
                      <th className="px-4 py-3">Streak</th>
                      <th className="px-4 py-3">EXP</th>
                      <th className="px-4 py-3">Badges</th>
                      <th className="px-4 py-3 text-right">Profile</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200/80 dark:divide-[#1E2433]">
                    {(studentsData?.students || []).map((s) => (
                      <tr key={s.id} className="hover:bg-slate-50 dark:hover:bg-[#141822]">
                        <td className="px-4 py-3">
                          <p className="font-semibold text-slate-900 dark:text-white">{s.full_name}</p>
                          <p className="text-[11px] text-slate-500 dark:text-slate-400">{s.email}</p>
                        </td>
                        <td className="px-4 py-3 font-mono">{s.reg_number || '—'}</td>
                        <td className="px-4 py-3">{s.cgpa ?? '—'}</td>
                        <td className="px-4 py-3">{s.completed_interviews}</td>
                        <td className="px-4 py-3 font-semibold">{s.avg_score ?? '—'}</td>
                        <td className="px-4 py-3">{s.current_streak}d</td>
                        <td className="px-4 py-3">{s.exp_balance.toLocaleString()}</td>
                        <td className="px-4 py-3">{s.badges_count}</td>
                        <td className="px-4 py-3 text-right">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => handleOpenStudent(s.id)}
                          >
                            View Profile
                          </Button>
                        </td>
                      </tr>
                    ))}
                    {(studentsData?.students || []).length === 0 && (
                      <tr>
                        <td colSpan={9} className="px-4 py-8 text-center text-slate-500 dark:text-slate-400">
                          No students matched your search.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        )}

        {/* ========================= SHORTLISTING TAB ========================= */}
        {activeTab === 'shortlist' && (
          <div className="space-y-6">
            <Card className="p-5 space-y-5">
              <div>
                <h2 className="text-base font-bold text-slate-900 dark:text-white">
                  Shortlisting Criteria
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                  Select the boxes below to enable filters, then enter minimum values below.
                </p>
              </div>

              {/* Checkbox selector grid */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
                {[
                  { label: 'Average Performance', checked: useAvgScore, onChange: setUseAvgScore },
                  { label: 'CGPA', checked: useCgpa, onChange: setUseCgpa },
                  { label: '12th Percentage', checked: useTwelfth, onChange: setUseTwelfth },
                  { label: '10th Percentage', checked: useTenth, onChange: setUseTenth },
                  { label: 'No Active Backlogs', checked: noActiveBacklogs, onChange: setNoActiveBacklogs },
                ].map((opt) => (
                  <label
                    key={opt.label}
                    className={`flex items-center gap-2.5 p-3 rounded-xl border text-xs font-semibold cursor-pointer transition-colors ${
                      opt.checked
                        ? 'bg-indigo-50 dark:bg-indigo-500/15 border-indigo-400 text-indigo-800 dark:text-indigo-200'
                        : 'bg-slate-50 dark:bg-[#141822] border-slate-200 dark:border-[#222838] text-slate-700 dark:text-slate-300'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={opt.checked}
                      onChange={(e) => opt.onChange(e.target.checked)}
                      className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                    />
                    <span>{opt.label}</span>
                  </label>
                ))}
              </div>

              {/* Conditional value inputs for checked boxes */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                {useAvgScore && (
                  <label className="space-y-1 text-xs">
                    <span className="font-semibold text-slate-700 dark:text-slate-300">
                      Min Avg Interview Score (0–100)
                    </span>
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="1"
                      value={minAvgScore}
                      onChange={(e) => setMinAvgScore(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-[#222838] bg-white dark:bg-[#0D1017] text-slate-900 dark:text-white"
                    />
                  </label>
                )}

                {useCgpa && (
                  <label className="space-y-1 text-xs">
                    <span className="font-semibold text-slate-700 dark:text-slate-300">
                      Min CGPA (0–10)
                    </span>
                    <input
                      type="number"
                      min="0"
                      max="10"
                      step="0.1"
                      value={minCgpa}
                      onChange={(e) => setMinCgpa(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-[#222838] bg-white dark:bg-[#0D1017] text-slate-900 dark:text-white"
                    />
                  </label>
                )}

                {useTwelfth && (
                  <label className="space-y-1 text-xs">
                    <span className="font-semibold text-slate-700 dark:text-slate-300">
                      Min 12th Percentage (%)
                    </span>
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="0.5"
                      value={minTwelfth}
                      onChange={(e) => setMinTwelfth(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-[#222838] bg-white dark:bg-[#0D1017] text-slate-900 dark:text-white"
                    />
                  </label>
                )}

                {useTenth && (
                  <label className="space-y-1 text-xs">
                    <span className="font-semibold text-slate-700 dark:text-slate-300">
                      Min 10th Percentage (%)
                    </span>
                    <input
                      type="number"
                      min="0"
                      max="100"
                      step="0.5"
                      value={minTenth}
                      onChange={(e) => setMinTenth(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-[#222838] bg-white dark:bg-[#0D1017] text-slate-900 dark:text-white"
                    />
                  </label>
                )}
              </div>

              <div className="flex flex-col sm:flex-row sm:items-end gap-3 pt-2 border-t border-slate-200/80 dark:border-[#1E2433]">
                <label className="space-y-1 text-xs flex-1">
                  <span className="font-semibold text-slate-700 dark:text-slate-300">
                    Shortlist Title <span className="text-rose-500">*</span>
                  </span>
                  <input
                    type="text"
                    required
                    value={shortlistTitle}
                    onChange={(e) => setShortlistTitle(e.target.value)}
                    placeholder="e.g. Campus Drive Round 1"
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 dark:border-[#222838] bg-white dark:bg-[#0D1017] text-slate-900 dark:text-white"
                  />
                </label>

                <Button
                  variant="secondary"
                  size="sm"
                  disabled={shortlistLoading || exportingPreview}
                  onClick={handlePreviewShortlist}
                >
                  {shortlistLoading ? 'Filtering...' : 'Filter Students'}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  iconLeft={Download}
                  disabled={shortlistLoading || exportingPreview}
                  onClick={handleExportPreviewCsv}
                >
                  {exportingPreview ? 'Exporting...' : 'Export CSV'}
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  disabled={shortlistLoading || exportingPreview}
                  onClick={handleSaveShortlist}
                >
                  Save Shortlist
                </Button>
              </div>

              {shortlistNotice && (
                <div className="rounded-xl border border-emerald-200 dark:border-emerald-500/30 bg-emerald-50 dark:bg-emerald-500/10 px-3.5 py-2.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300 flex items-center gap-2">
                  <CheckCircle2 className="w-4 h-4" />
                  <span>{shortlistNotice}</span>
                </div>
              )}
            </Card>

            {shortlistResult && (
              <Card className="p-5 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                    Matching Students: {shortlistResult.matched_count}
                  </h3>
                  <div className="flex flex-wrap gap-1.5">
                    {formatCriteria(shortlistResult.criteria_json).map((tag) => (
                      <Badge key={tag} variant="indigo" size="sm">
                        {tag}
                      </Badge>
                    ))}
                  </div>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-100/80 dark:bg-[#141822] text-slate-500 dark:text-slate-400 uppercase tracking-wider text-[10px]">
                      <tr>
                        <th className="px-3 py-2.5">Student</th>
                        <th className="px-3 py-2.5">Avg Score</th>
                        <th className="px-3 py-2.5">CGPA</th>
                        <th className="px-3 py-2.5">12th %</th>
                        <th className="px-3 py-2.5">10th %</th>
                        <th className="px-3 py-2.5">Backlogs</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200/80 dark:divide-[#1E2433]">
                      {shortlistResult.students.map((s) => (
                        <tr key={s.id}>
                          <td className="px-3 py-2.5">
                            <p className="font-semibold text-slate-900 dark:text-white">{s.full_name}</p>
                            <p className="text-[11px] text-slate-500 dark:text-slate-400">{s.email}</p>
                          </td>
                          <td className="px-3 py-2.5 font-semibold">{s.avg_score ?? '—'}</td>
                          <td className="px-3 py-2.5">{s.cgpa ?? '—'}</td>
                          <td className="px-3 py-2.5">{s.twelfth_percentage ?? '—'}</td>
                          <td className="px-3 py-2.5">{s.tenth_percentage ?? '—'}</td>
                          <td className="px-3 py-2.5">{s.active_backlogs ?? '—'}</td>
                        </tr>
                      ))}
                      {shortlistResult.students.length === 0 && (
                        <tr>
                          <td colSpan={6} className="px-3 py-6 text-center text-slate-500 dark:text-slate-400">
                            No students match the selected criteria.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </Card>
            )}
          </div>
        )}

        {/* ========================= ALL HISTORY TAB ========================= */}
        {activeTab === 'history' && (
          <Card className="p-5 space-y-4">
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              Shortlisting History
            </h2>

            {shortlists.length === 0 ? (
              <p className="text-xs text-slate-500 dark:text-slate-400 py-6 text-center">
                No shortlisting runs recorded yet.
              </p>
            ) : (
              <div className="divide-y divide-slate-200/80 dark:divide-[#1E2433]">
                {shortlists.map((item) => {
                  const isRenaming = renamingId === item.id;
                  const isBusy = mutatingShortlistId === item.id;
                  return (
                    <div
                      key={item.id}
                      className="py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                    >
                      <div className="space-y-1.5 flex-1">
                        {isRenaming ? (
                          <div className="flex flex-wrap items-center gap-2">
                            <input
                              type="text"
                              value={renameValue}
                              onChange={(e) => setRenameValue(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') handleSaveRename(item.id);
                                if (e.key === 'Escape') {
                                  setRenamingId(null);
                                  setRenameValue('');
                                }
                              }}
                              aria-label="New shortlist title"
                              className="px-3 py-1.5 rounded-lg border border-indigo-400 bg-white dark:bg-[#0D1017] text-sm text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                            />
                            <Button
                              variant="primary"
                              size="sm"
                              disabled={isBusy}
                              onClick={() => handleSaveRename(item.id)}
                            >
                              Save
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              disabled={isBusy}
                              onClick={() => {
                                setRenamingId(null);
                                setRenameValue('');
                              }}
                            >
                              Cancel
                            </Button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => handleOpenShortlistDetail(item.id)}
                            className="text-base sm:text-lg font-bold text-slate-900 dark:text-white hover:text-indigo-600 dark:hover:text-indigo-400 leading-snug text-left cursor-pointer"
                          >
                            {item.title}
                          </button>
                        )}
                        <div className="flex flex-wrap gap-1.5">
                          {formatCriteria(item.criteria_json).map((tag) => (
                            <Badge key={tag} variant="neutral" size="sm">
                              {tag}
                            </Badge>
                          ))}
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 flex-shrink-0">
                        <div className="text-right mr-1">
                          <p className="text-sm font-bold text-indigo-600 dark:text-indigo-400">
                            {item.matched_count} students
                          </p>
                          <p className="text-[11px] text-slate-500 dark:text-slate-400">
                            {new Date(item.created_at).toLocaleString()}
                          </p>
                        </div>
                        <Button
                          variant="outline"
                          size="sm"
                          iconLeft={Eye}
                          disabled={isBusy}
                          onClick={() => handleOpenShortlistDetail(item.id)}
                        >
                          View
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          iconLeft={Pencil}
                          disabled={isBusy || isRenaming}
                          onClick={() => handleStartRename(item)}
                        >
                          Rename
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          iconLeft={Download}
                          disabled={exportingId === item.id || isBusy}
                          onClick={() => handleExportCsv(item)}
                        >
                          {exportingId === item.id ? 'Exporting...' : 'Export CSV'}
                        </Button>
                        <button
                          type="button"
                          aria-label={`Delete shortlist ${item.title}`}
                          disabled={isBusy}
                          onClick={() => handleDeleteShortlist(item)}
                          className="inline-flex items-center justify-center p-2 rounded-lg border border-rose-200 dark:border-rose-500/30 text-rose-600 dark:text-rose-400 hover:bg-rose-50 dark:hover:bg-rose-500/10 disabled:opacity-50 cursor-pointer"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>
        )}
      </main>

      {/* Incomplete Profile Students Modal */}
      {incompleteModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/70 backdrop-blur-sm"
          onClick={closeIncompleteModal}
          role="dialog"
          aria-modal="true"
          aria-label="Incomplete profile students"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-3xl max-h-[85vh] overflow-y-auto rounded-2xl bg-white dark:bg-[#11141C] border border-slate-200 dark:border-[#252C3D] shadow-2xl p-6 space-y-4"
          >
            <div className="flex items-start justify-between gap-3 pb-3 border-b border-slate-200/80 dark:border-[#1E2433]">
              <div>
                <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                  Incomplete Profile Students
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {incompleteStudents.length} student{incompleteStudents.length === 1 ? '' : 's'} yet to complete onboarding
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  iconLeft={Download}
                  disabled={exportingIncomplete || incompleteStudents.length === 0}
                  onClick={handleExportIncomplete}
                >
                  {exportingIncomplete ? 'Exporting...' : 'Export CSV'}
                </Button>
                <button
                  type="button"
                  onClick={closeIncompleteModal}
                  aria-label="Close incomplete profiles modal"
                  className="w-8 h-8 rounded-lg bg-slate-100 dark:bg-[#1A202E] text-slate-500 flex items-center justify-center cursor-pointer"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {incompleteLoading ? (
              <p className="text-sm text-slate-500 dark:text-slate-400 text-center py-8">
                Loading incomplete profiles...
              </p>
            ) : incompleteError ? (
              <div className="rounded-xl border border-rose-200 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-500/10 px-4 py-3 text-xs font-semibold text-rose-700 dark:text-rose-300">
                {incompleteError}
              </div>
            ) : incompleteStudents.length === 0 ? (
              <p className="text-sm text-slate-500 dark:text-slate-400 text-center py-6">
                All students have completed their profiles.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-100/80 dark:bg-[#141822] text-slate-500 dark:text-slate-400 uppercase tracking-wider text-[10px]">
                    <tr>
                      <th className="px-3 py-2.5">Student</th>
                      <th className="px-3 py-2.5">Reg Number</th>
                      <th className="px-3 py-2.5">Joined</th>
                      <th className="px-3 py-2.5">Last Login</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200/80 dark:divide-[#1E2433]">
                    {incompleteStudents.map((s) => (
                      <tr key={s.id}>
                        <td className="px-3 py-2.5">
                          <p className="font-semibold text-slate-900 dark:text-white">{s.full_name}</p>
                          <p className="text-[11px] text-slate-500 dark:text-slate-400">{s.email}</p>
                        </td>
                        <td className="px-3 py-2.5 font-mono">{s.reg_number || '—'}</td>
                        <td className="px-3 py-2.5">
                          {s.created_at ? new Date(s.created_at).toLocaleDateString() : '—'}
                        </td>
                        <td className="px-3 py-2.5">
                          {s.last_login_at ? new Date(s.last_login_at).toLocaleDateString() : 'Never'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Saved Shortlist Detail Modal */}
      {(shortlistDetailLoading || selectedShortlistDetail || shortlistDetailError) && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/70 backdrop-blur-sm"
          onClick={closeShortlistDetailModal}
          role="dialog"
          aria-modal="true"
          aria-label="Shortlist matched students"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-3xl max-h-[85vh] overflow-y-auto rounded-2xl bg-white dark:bg-[#11141C] border border-slate-200 dark:border-[#252C3D] shadow-2xl p-6 space-y-4"
          >
            {shortlistDetailLoading ? (
              <p className="text-sm text-slate-500 dark:text-slate-400 text-center py-8">
                Rechecking shortlist eligibility against current student data...
              </p>
            ) : shortlistDetailError ? (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-base font-bold text-slate-900 dark:text-white">
                    Unable to load shortlist
                  </h3>
                  <button
                    type="button"
                    onClick={closeShortlistDetailModal}
                    aria-label="Close shortlist detail modal"
                    className="w-8 h-8 rounded-lg bg-slate-100 dark:bg-[#1A202E] text-slate-500 flex items-center justify-center cursor-pointer"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
                <div className="rounded-xl border border-rose-200 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-500/10 px-4 py-3 text-xs font-semibold text-rose-700 dark:text-rose-300">
                  {shortlistDetailError}
                </div>
              </div>
            ) : (
              <>
                <div className="flex items-start justify-between gap-3 pb-3 border-b border-slate-200/80 dark:border-[#1E2433]">
                  <div className="space-y-1.5">
                    <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                      {selectedShortlistDetail.shortlisting.title}
                    </h3>
                    <div className="flex flex-wrap gap-1.5">
                      {formatCriteria(selectedShortlistDetail.shortlisting.criteria_json).map((tag) => (
                        <Badge key={tag} variant="indigo" size="sm">
                          {tag}
                        </Badge>
                      ))}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      iconLeft={Download}
                      disabled={exportingId === selectedShortlistDetail.shortlisting.id}
                      onClick={() => handleExportCsv(selectedShortlistDetail.shortlisting)}
                    >
                      Export CSV
                    </Button>
                    <button
                      type="button"
                      onClick={closeShortlistDetailModal}
                      aria-label="Close shortlist detail modal"
                      className="w-8 h-8 rounded-lg bg-slate-100 dark:bg-[#1A202E] text-slate-500 flex items-center justify-center cursor-pointer"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-3 text-xs">
                  <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-500/10">
                    <p className="text-emerald-700 dark:text-emerald-300">Currently Eligible</p>
                    <p className="text-lg font-bold text-emerald-700 dark:text-emerald-300">
                      {selectedShortlistDetail.eligible_students.length}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl bg-amber-50 dark:bg-amber-500/10">
                    <p className="text-amber-700 dark:text-amber-300">No Longer Eligible</p>
                    <p className="text-lg font-bold text-amber-700 dark:text-amber-300">
                      {selectedShortlistDetail.ineligible_count}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl bg-slate-100 dark:bg-[#141822]">
                    <p className="text-slate-600 dark:text-slate-400">Deleted Accounts</p>
                    <p className="text-lg font-bold text-slate-900 dark:text-white">
                      {selectedShortlistDetail.deleted_count}
                    </p>
                  </div>
                </div>

                {selectedShortlistDetail.eligible_students.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400 py-6 text-center">
                    No students from this saved shortlist currently meet the criteria.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-100/80 dark:bg-[#141822] text-slate-500 dark:text-slate-400 uppercase tracking-wider text-[10px]">
                        <tr>
                          <th className="px-3 py-2.5">Student</th>
                          <th className="px-3 py-2.5">Reg Number</th>
                          <th className="px-3 py-2.5">Avg Score</th>
                          <th className="px-3 py-2.5">CGPA</th>
                          <th className="px-3 py-2.5">Backlogs</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-200/80 dark:divide-[#1E2433]">
                        {selectedShortlistDetail.eligible_students.map((s) => (
                          <tr key={s.id}>
                            <td className="px-3 py-2.5">
                              <p className="font-semibold text-slate-900 dark:text-white">{s.full_name}</p>
                              <p className="text-[11px] text-slate-500 dark:text-slate-400">{s.email}</p>
                            </td>
                            <td className="px-3 py-2.5 font-mono">{s.reg_number || '—'}</td>
                            <td className="px-3 py-2.5 font-semibold">{s.avg_score ?? '—'}</td>
                            <td className="px-3 py-2.5">{s.cgpa ?? '—'}</td>
                            <td className="px-3 py-2.5">{s.active_backlogs ?? '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}

      {/* Student Performance Profile Modal */}
      {(detailLoading || selectedStudentDetail || detailError) && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/70 backdrop-blur-sm"
          onClick={closeStudentModal}
          role="dialog"
          aria-modal="true"
        >
          <div
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-3xl max-h-[88vh] overflow-y-auto rounded-2xl bg-white dark:bg-[#11141C] border border-slate-200 dark:border-[#252C3D] shadow-2xl p-6 space-y-5"
          >
            {detailLoading ? (
              <p className="text-sm text-slate-500 dark:text-slate-400 text-center py-8">
                Loading student performance profile...
              </p>
            ) : detailError ? (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-base font-bold text-slate-900 dark:text-white">
                    Unable to load student profile
                  </h3>
                  <button
                    type="button"
                    onClick={closeStudentModal}
                    aria-label="Close student profile"
                    className="w-8 h-8 rounded-lg bg-slate-100 dark:bg-[#1A202E] text-slate-500 flex items-center justify-center cursor-pointer"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
                <div className="rounded-xl border border-rose-200 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-500/10 px-4 py-3 text-xs font-semibold text-rose-700 dark:text-rose-300">
                  {detailError}
                </div>
              </div>
            ) : (
              <>
                <div className="flex items-start justify-between gap-3 pb-3 border-b border-slate-200/80 dark:border-[#1E2433]">
                  <div>
                    <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                      {selectedStudentDetail.student.full_name}
                    </h3>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {selectedStudentDetail.student.email}
                      {selectedStudentDetail.student.reg_number
                        ? ` • ${selectedStudentDetail.student.reg_number}`
                        : ''}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={closeStudentModal}
                    aria-label="Close student profile"
                    className="w-8 h-8 rounded-lg bg-slate-100 dark:bg-[#1A202E] text-slate-500 flex items-center justify-center cursor-pointer"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                {/* Academic Info */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-[#141822]">
                    <p className="text-slate-500 dark:text-slate-400">CGPA</p>
                    <p className="text-base font-bold text-slate-900 dark:text-white">
                      {selectedStudentDetail.student.cgpa ?? '—'}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-[#141822]">
                    <p className="text-slate-500 dark:text-slate-400">10th %</p>
                    <p className="text-base font-bold text-slate-900 dark:text-white">
                      {selectedStudentDetail.student.tenth_percentage ?? '—'}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-[#141822]">
                    <p className="text-slate-500 dark:text-slate-400">12th %</p>
                    <p className="text-base font-bold text-slate-900 dark:text-white">
                      {selectedStudentDetail.student.twelfth_percentage ?? '—'}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl bg-slate-50 dark:bg-[#141822]">
                    <p className="text-slate-500 dark:text-slate-400">Active Backlogs</p>
                    <p className="text-base font-bold text-slate-900 dark:text-white">
                      {selectedStudentDetail.student.active_backlogs ?? '—'}
                    </p>
                  </div>
                </div>

                {/* Interview & Gamification Stats */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                  <div className="p-3 rounded-xl border border-slate-200 dark:border-[#222838]">
                    <p className="text-slate-500 dark:text-slate-400">Completed Interviews</p>
                    <p className="text-base font-bold text-slate-900 dark:text-white">
                      {selectedStudentDetail.student.completed_interviews}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-slate-200 dark:border-[#222838]">
                    <p className="text-slate-500 dark:text-slate-400">Average Score</p>
                    <p className="text-base font-bold text-indigo-600 dark:text-indigo-400">
                      {selectedStudentDetail.student.avg_score ?? '—'}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-slate-200 dark:border-[#222838]">
                    <p className="text-slate-500 dark:text-slate-400">Highest Score</p>
                    <p className="text-base font-bold text-emerald-600 dark:text-emerald-400">
                      {selectedStudentDetail.student.highest_score ?? '—'}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-slate-200 dark:border-[#222838]">
                    <p className="text-slate-500 dark:text-slate-400">Streak (Cur / Best)</p>
                    <p className="text-base font-bold text-amber-600 dark:text-amber-400">
                      {selectedStudentDetail.student.current_streak}d / {selectedStudentDetail.student.longest_streak}d
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-slate-200 dark:border-[#222838]">
                    <p className="text-slate-500 dark:text-slate-400">Total EXP</p>
                    <p className="text-base font-bold text-slate-900 dark:text-white">
                      {selectedStudentDetail.student.exp_balance.toLocaleString()}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-slate-200 dark:border-[#222838]">
                    <p className="text-slate-500 dark:text-slate-400">Total SP</p>
                    <p className="text-base font-bold text-cyan-600 dark:text-cyan-400">
                      {selectedStudentDetail.student.streak_points.toLocaleString()} SP
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-slate-200 dark:border-[#222838]">
                    <p className="text-slate-500 dark:text-slate-400">Learning Tasks Done</p>
                    <p className="text-base font-bold text-slate-900 dark:text-white">
                      {selectedStudentDetail.learning_progress.completed_tasks}
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-slate-200 dark:border-[#222838]">
                    <p className="text-slate-500 dark:text-slate-400">Active Days (30d)</p>
                    <p className="text-base font-bold text-slate-900 dark:text-white">
                      {selectedStudentDetail.learning_progress.active_days_recent}
                    </p>
                  </div>
                </div>

                {/* Earned Badges */}
                <div className="space-y-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Earned Badges ({selectedStudentDetail.badges.length})
                  </h4>
                  {selectedStudentDetail.badges.length === 0 ? (
                    <p className="text-xs text-slate-500 dark:text-slate-400">No badges earned yet.</p>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {selectedStudentDetail.badges.map((b) => (
                        <div
                          key={`${b.badge_code}-${b.awarded_at}`}
                          className="flex items-center gap-2 px-2.5 py-1.5 rounded-xl bg-slate-50 dark:bg-[#141822] border border-slate-200 dark:border-[#222838]"
                        >
                          {b.image_url ? (
                            <img
                              src={buildMediaUrl(b.image_url)}
                              alt={b.badge_name}
                              className="w-6 h-6 object-contain"
                            />
                          ) : (
                            <Award className="w-4 h-4 text-amber-500" />
                          )}
                          <span className="text-xs font-semibold text-slate-900 dark:text-white">
                            {b.badge_name}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Individual Interview Scores */}
                <div className="space-y-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    Individual Interview Scores
                  </h4>
                  {selectedStudentDetail.interviews.length === 0 ? (
                    <p className="text-xs text-slate-500 dark:text-slate-400">No interviews taken yet.</p>
                  ) : (
                    <div className="divide-y divide-slate-200/80 dark:divide-[#1E2433] border border-slate-200/80 dark:border-[#1E2433] rounded-xl">
                      {selectedStudentDetail.interviews.map((iv) => (
                        <div key={iv.session_id} className="px-3.5 py-2.5 flex items-center justify-between text-xs">
                          <div>
                            <p className="font-semibold text-slate-900 dark:text-white">
                              Session #{String(iv.session_id).slice(0, 8)}
                            </p>
                            <p className="text-[11px] text-slate-500 dark:text-slate-400">
                              {iv.started_at ? new Date(iv.started_at).toLocaleDateString() : '—'} • {iv.completed_questions} questions • {iv.status}
                            </p>
                          </div>
                          <span className="font-bold text-indigo-600 dark:text-indigo-400">
                            {iv.overall_score !== null ? `${iv.overall_score} / 100` : '—'}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
