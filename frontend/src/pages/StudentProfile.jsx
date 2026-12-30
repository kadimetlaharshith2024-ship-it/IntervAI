import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { GraduationCap, CheckCircle2, AlertCircle } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { updateStudentProfile } from '../api/auth';
import { Button, Card, Input } from '../components/ui';

const REG_NUMBER_REGEX = /^\d{2}[A-Za-z]{3}\d{4,5}$/;

export default function StudentProfile() {
  const { user, updateUser } = useAuth();
  const navigate = useNavigate();

  const [regNumber, setRegNumber] = useState('');
  const [cgpa, setCgpa] = useState('');
  const [tenthPercentage, setTenthPercentage] = useState('');
  const [twelfthPercentage, setTwelfthPercentage] = useState('');
  const [activeBacklogs, setActiveBacklogs] = useState('0');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [success, setSuccess] = useState(null);

  useEffect(() => {
    if (!user) return;
    if (user.reg_number) setRegNumber(String(user.reg_number));
    if (user.cgpa !== null && user.cgpa !== undefined) setCgpa(String(user.cgpa));
    if (user.tenth_percentage !== null && user.tenth_percentage !== undefined) {
      setTenthPercentage(String(user.tenth_percentage));
    }
    if (user.twelfth_percentage !== null && user.twelfth_percentage !== undefined) {
      setTwelfthPercentage(String(user.twelfth_percentage));
    }
    if (user.active_backlogs !== null && user.active_backlogs !== undefined) {
      setActiveBacklogs(String(user.active_backlogs));
    }
  }, [user]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setSuccess(null);

    const normalizedReg = regNumber.trim().toUpperCase();
    if (!REG_NUMBER_REGEX.test(normalizedReg)) {
      setError('Reg Number must match format like 24BCE1234 or 24BCE12345 (2 digits, 3 letters, then 4 or 5 digits only).');
      return;
    }

    const cgpaNum = Number(cgpa);
    const tenthNum = Number(tenthPercentage);
    const twelfthNum = Number(twelfthPercentage);
    const backlogsNum = Number(activeBacklogs);

    if (!Number.isFinite(cgpaNum) || cgpaNum < 0 || cgpaNum > 10) {
      setError('CGPA must be between 0 and 10.');
      return;
    }
    if (!Number.isFinite(tenthNum) || tenthNum < 0 || tenthNum > 100) {
      setError('10th class percentage must be between 0 and 100.');
      return;
    }
    if (!Number.isFinite(twelfthNum) || twelfthNum < 0 || twelfthNum > 100) {
      setError('12th class percentage must be between 0 and 100.');
      return;
    }
    if (!Number.isInteger(backlogsNum) || backlogsNum < 0) {
      setError('Active backlogs must be a whole number (0 or more).');
      return;
    }

    setSaving(true);
    try {
      const updated = await updateStudentProfile({
        regNumber: normalizedReg,
        cgpa: cgpaNum,
        tenthPercentage: tenthNum,
        twelfthPercentage: twelfthNum,
        activeBacklogs: backlogsNum,
      });
      updateUser(updated);
      setSuccess('Academic profile saved successfully.');

      // First-time onboarding goes straight to the dashboard after saving
      if (!user?.profile_completed) {
        navigate('/dashboard', { replace: true });
      }
    } catch (err) {
      const detail = err.response?.data?.detail;
      const message = Array.isArray(detail)
        ? detail.map((d) => d.msg || String(d)).join(', ')
        : typeof detail === 'string'
        ? detail
        : err.message || 'Unable to save profile.';
      setError(message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-2xl mx-auto space-y-6 animate-fadeIn">
      <div className="space-y-1 pb-4 border-b border-slate-200/80 dark:border-[#1E2433]">
        <div className="flex items-center gap-2">
          <GraduationCap className="w-5 h-5 text-indigo-600 dark:text-indigo-400" />
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Student Academic Profile
          </h1>
        </div>
        <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400">
          Provide your academic details for placement shortlisting and performance tracking.
        </p>
      </div>

      {!user?.profile_completed && (
        <div className="rounded-xl border border-amber-200 dark:border-amber-500/30 bg-amber-50/80 dark:bg-amber-500/10 px-4 py-3 text-xs font-medium text-amber-800 dark:text-amber-200 flex items-start gap-2.5">
          <AlertCircle className="w-4 h-4 flex-shrink-0 mt-0.5" />
          <span>
            Please complete your academic profile once to unlock your dashboard. You can update it anytime later.
          </span>
        </div>
      )}

      <Card className="p-6">
        <form onSubmit={handleSubmit} className="space-y-5">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="sm:col-span-2">
              <Input
                label="Registration Number (Reg Number)"
                type="text"
                required
                maxLength={10}
                placeholder="e.g. 24BCE1234 or 24BCE12345"
                value={regNumber}
                onChange={(e) => setRegNumber(e.target.value.toUpperCase())}
              />
            </div>
            <Input
              label="CGPA (out of 10)"
              type="number"
              step="0.01"
              min="0"
              max="10"
              required
              placeholder="e.g. 8.45"
              value={cgpa}
              onChange={(e) => setCgpa(e.target.value)}
            />
            <Input
              label="Active Backlogs"
              type="number"
              step="1"
              min="0"
              max="50"
              required
              placeholder="0"
              value={activeBacklogs}
              onChange={(e) => setActiveBacklogs(e.target.value)}
            />
            <Input
              label="10th Class Percentage (%)"
              type="number"
              step="0.01"
              min="0"
              max="100"
              required
              placeholder="e.g. 92.5"
              value={tenthPercentage}
              onChange={(e) => setTenthPercentage(e.target.value)}
            />
            <Input
              label="12th Class Percentage (%)"
              type="number"
              step="0.01"
              min="0"
              max="100"
              required
              placeholder="e.g. 89.0"
              value={twelfthPercentage}
              onChange={(e) => setTwelfthPercentage(e.target.value)}
            />
          </div>

          {error && (
            <div className="rounded-xl border border-rose-200 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-500/10 px-3.5 py-2.5 text-xs font-semibold text-rose-700 dark:text-rose-300">
              {error}
            </div>
          )}

          {success && (
            <div className="rounded-xl border border-emerald-200 dark:border-emerald-500/30 bg-emerald-50 dark:bg-emerald-500/10 px-3.5 py-2.5 text-xs font-semibold text-emerald-700 dark:text-emerald-300 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4" />
              <span>{success}</span>
            </div>
          )}

          <div className="flex items-center justify-end gap-2.5 pt-2">
            {user?.profile_completed && (
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => navigate('/dashboard')}
              >
                Back to Dashboard
              </Button>
            )}
            <Button type="submit" variant="primary" size="sm" disabled={saving}>
              {saving ? 'Saving...' : user?.profile_completed ? 'Update Profile' : 'Save & Continue'}
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}
