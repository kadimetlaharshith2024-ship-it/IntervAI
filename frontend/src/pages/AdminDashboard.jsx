import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Activity,
  Award,
  BarChart3,
  CheckCircle2,
  Download,
  Filter,
  Flame,
  History,
  LogOut,
  Search,
  ShieldCheck,
  Sparkles,
  Trophy,
  Users,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import {
  exportAdminShortlistCsv,
  getAdminOverview,
  getAdminStudentDetail,
  listAdminShortlists,
  listAdminStudents,
  previewAdminShortlist,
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
  const [shortlistNotice, setShortlistNotice] = useState(null);
  const [exportingId, setExportingId] = useState(null);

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

  useEffect(() => {
    loadOverviewAndHistory();
    loadStudents('');
  }, [loadOverviewAndHistory, loadStudents]);

  const handleOpenStudent = async (studentId) => {
    setDetailLoading(true);
    setSelectedStudentDetail(null);
    try {
      const detail = await getAdminStudentDetail(studentId);
      setSelectedStudentDetail(detail);
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Could not load student profile.');
    } finally {
      setDetailLoading(false);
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
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Failed to export CSV.');
    } finally {
      setExportingId(null);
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
        {activeTab === 'overview' && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <Card className="p-4 space-y-1.5">
                <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
                  <span>Total Users</span>
                  <Users className="w-4 h-4 text-indigo-500" />
                </div>
                <p className="text-2xl font-bold text-slate-900 dark:text-white">
                  {loading ? '—' : overview?.total_users ?? 0}
                </p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">Registered students</p>
              </Card>

              <Card className="p-4 space-y-1.5">
                <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
                  <span>Daily Users</span>
                  <Activity className="w-4 h-4 text-emerald-500" />
                </div>
                <p className="text-2xl font-bold text-slate-900 dark:text-white">
                  {loading ? '—' : overview?.daily_users ?? 0}
                </p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">Logged in or practiced today</p>
              </Card>

              <Card className="p-4 space-y-1.5">
                <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
                  <span>Active Users (7d)</span>
                  <Sparkles className="w-4 h-4 text-cyan-500" />
                </div>
                <p className="text-2xl font-bold text-slate-900 dark:text-white">
                  {loading ? '—' : overview?.active_users ?? 0}
                </p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">Active in last 7 days</p>
              </Card>

              <Card className="p-4 space-y-1.5">
                <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
                  <span>Average Score</span>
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
                  {overview?.total_completed_interviews ?? 0} completed interviews
                </p>
              </Card>
            </div>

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
                        <p className="text-sm font-semibold text-slate-900 dark:text-white">
                          {item.title}
                        </p>
                        <div className="flex flex-wrap gap-1.5">
                          {formatCriteria(item.criteria_json).map((tag) => (
                            <Badge key={tag} variant="neutral" size="sm">
                              {tag}
                            </Badge>
                          ))}
                        </div>
                      </div>
                      <div className="text-right flex-shrink-0">
                        <p className="text-sm font-bold text-indigo-600 dark:text-indigo-400">
                          {item.matched_count} matched
                        </p>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                          {new Date(item.created_at).toLocaleDateString()}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
        )}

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
                  disabled={shortlistLoading}
                  onClick={handlePreviewShortlist}
                >
                  {shortlistLoading ? 'Filtering...' : 'Filter Students'}
                </Button>
                <Button
                  variant="primary"
                  size="sm"
                  disabled={shortlistLoading}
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
                {shortlists.map((item) => (
                  <div key={item.id} className="py-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                    <div className="space-y-1.5">
                      <p className="text-base sm:text-lg font-bold text-slate-900 dark:text-white leading-snug">
                        {item.title}
                      </p>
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
                          {item.matched_count} students
                        </p>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                          {new Date(item.created_at).toLocaleString()}
                        </p>
                      </div>
                      <Button
                        variant="outline"
                        size="sm"
                        iconLeft={Download}
                        disabled={exportingId === item.id}
                        onClick={() => handleExportCsv(item)}
                      >
                        {exportingId === item.id ? 'Exporting...' : 'Export CSV'}
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
        )}
      </main>

      {/* Student Performance Profile Modal */}
      {(detailLoading || selectedStudentDetail) && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-950/70 backdrop-blur-sm"
          onClick={() => setSelectedStudentDetail(null)}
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
                    onClick={() => setSelectedStudentDetail(null)}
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
