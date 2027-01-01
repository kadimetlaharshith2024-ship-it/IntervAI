import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import AdminDashboard from '../AdminDashboard';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
}));

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    user: { email: 'head@admin.io', role: 'admin' },
    logout: vi.fn(),
  }),
}));

vi.mock('../../api/admin', () => ({
  getAdminOverview: vi.fn(),
  getMonthlyActivityTrend: vi.fn(),
  listAdminStudents: vi.fn(),
  listIncompleteStudents: vi.fn(),
  exportIncompleteStudentsCsv: vi.fn(),
  getAdminStudentDetail: vi.fn(),
  previewAdminShortlist: vi.fn(),
  exportAdminShortlistPreviewCsv: vi.fn(),
  saveAdminShortlist: vi.fn(),
  listAdminShortlists: vi.fn(),
  getAdminShortlistDetail: vi.fn(),
  renameAdminShortlist: vi.fn(),
  deleteAdminShortlist: vi.fn(),
  exportAdminShortlistCsv: vi.fn(),
}));

import {
  deleteAdminShortlist,
  exportAdminShortlistPreviewCsv,
  getAdminOverview,
  getMonthlyActivityTrend,
  getAdminShortlistDetail,
  getAdminStudentDetail,
  listAdminShortlists,
  listAdminStudents,
  listIncompleteStudents,
  renameAdminShortlist,
} from '../../api/admin';

describe('AdminDashboard analytics and shortlist management', () => {
  const sampleOverview = {
    total_users: 10,
    daily_users: 3,
    active_users: 6,
    avg_score: 74.5,
    total_completed_interviews: 12,
    recent_shortlistings: [
      {
        id: 'sl-1',
        title: 'Campus Drive 1',
        criteria_json: { min_avg_score: 60 },
        matched_count: 4,
        matched_user_ids: ['u-1'],
        created_at: '2026-06-15T10:00:00Z',
      },
    ],
    score_distribution: [
      { label: '50-', min_score: 0, max_score: 50, count: 1, percentage: 10.0 },
      { label: '50–60', min_score: 50, max_score: 60, count: 1, percentage: 10.0 },
      { label: '60–70', min_score: 60, max_score: 70, count: 2, percentage: 20.0 },
      { label: '70–80', min_score: 70, max_score: 80, count: 3, percentage: 30.0 },
      { label: '80–90', min_score: 80, max_score: 90, count: 2, percentage: 20.0 },
      { label: '90–100', min_score: 90, max_score: 100, count: 1, percentage: 10.0 },
    ],
    activity_trend_7d: [
      { date: '2026-06-14', active_students: 2, login_count: 1, learning_count: 1, interview_count: 0 },
      { date: '2026-06-15', active_students: 4, login_count: 2, learning_count: 2, interview_count: 1 },
    ],
    activity_trend_30d: Array.from({ length: 30 }, (_, i) => {
      const d = new Date(Date.UTC(2026, 4, 17 + i));
      return {
        date: d.toISOString().slice(0, 10),
        active_students: i % 4,
        login_count: 1,
        learning_count: 0,
        interview_count: i === 20 ? 5 : i % 3,
      };
    }),
    profile_completion: {
      completed_students: 8,
      incomplete_students: 2,
      completion_percentage: 80.0,
    },
    common_knowledge_gaps: [
      {
        subtopic_key: 'joins',
        subtopic_display: 'SQL Joins',
        skill_name: 'SQL',
        student_count: 6,
        percentage: 60.0,
      },
    ],
    placement_readiness: {
      total_students: 10,
      placement_ready_students: 4,
      placement_ready_percentage: 40.0,
      criteria_description: 'Completed profile, 0 active backlogs, CGPA ≥ 7.0, ≥ 1 completed interview, and Avg Score ≥ 70.',
    },
  };

  const sampleStudents = {
    total_students: 1,
    top_performer: null,
    top_streak: null,
    top_exp: null,
    students: [
      {
        id: 'u-1',
        full_name: 'Alice Student',
        email: 'alice@example.com',
        reg_number: 'REG001',
        cgpa: 8.5,
        completed_interviews: 2,
        avg_score: 82.0,
        current_streak: 4,
        exp_balance: 500,
        badges_count: 2,
      },
    ],
  };

  const makeMonthlyTrend = (year, month, daysInMonth, peakDay = 10, peakCount = 5) => ({
    year,
    month,
    month_label: `${['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'][month - 1]} ${year}`,
    days_in_month: daysInMonth,
    total_student_days: peakCount,
    available_years: [2026, 2027],
    points: Array.from({ length: daysInMonth }, (_, i) => ({
      date: `${year}-${String(month).padStart(2, '0')}-${String(i + 1).padStart(2, '0')}`,
      active_students: i + 1 === peakDay ? peakCount : 0,
      login_count: 0,
      learning_count: 0,
      interview_count: i + 1 === peakDay ? peakCount : 0,
    })),
  });

  beforeEach(() => {
    vi.clearAllMocks();
    getAdminOverview.mockResolvedValue(sampleOverview);
    getMonthlyActivityTrend.mockResolvedValue(makeMonthlyTrend(2027, 1, 31, 21, 5));
    listAdminStudents.mockResolvedValue(sampleStudents);
    listAdminShortlists.mockResolvedValue({ shortlistings: sampleOverview.recent_shortlistings });
  });

  it('renders KPI cards and graphical overview analytics with 7d/30d toggle', async () => {
    render(<AdminDashboard />);

    await waitFor(() => {
      expect(screen.getAllByText('Total Students').length).toBeGreaterThanOrEqual(2);
      expect(screen.getByText('Active Students')).toBeInTheDocument();
      expect(screen.getByText('Average Interview Score')).toBeInTheDocument();
      expect(screen.getByText('Completed Interviews')).toBeInTheDocument();
    });

    expect(screen.getByText('Interview Score Distribution')).toBeInTheDocument();
    expect(screen.getByText('10 students by average score')).toBeInTheDocument();
    expect(screen.getByText('50-')).toBeInTheDocument();
    expect(screen.getByText('50–60')).toBeInTheDocument();
    expect(screen.getByText('60–70')).toBeInTheDocument();
    expect(screen.getByText('70–80')).toBeInTheDocument();
    expect(screen.getByText('80–90')).toBeInTheDocument();
    expect(screen.getByText('90–100')).toBeInTheDocument();
    expect(screen.getByText('Profile Completion')).toBeInTheDocument();
    expect(screen.getByText('80%')).toBeInTheDocument();
    expect(screen.getByText('Students vs Placement-Ready')).toBeInTheDocument();
    expect(screen.getByText('SQL Joins')).toBeInTheDocument();
    expect(screen.getByText('60%')).toBeInTheDocument();

    expect(screen.getByText(/Student Activity Trend/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '7 Days' })).not.toBeInTheDocument();
    expect(screen.getByLabelText('Select month')).toBeInTheDocument();
    expect(screen.getByLabelText('Select year')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /Monthly line graph/i })).toBeInTheDocument();
    expect(screen.getByText('1–5')).toBeInTheDocument();
    expect(screen.getByText('26–31')).toBeInTheDocument();
    expect(screen.getByText(/Peak \(5\)/i)).toBeInTheDocument();

    getMonthlyActivityTrend.mockResolvedValueOnce(makeMonthlyTrend(2026, 12, 31, 31, 4));
    fireEvent.click(screen.getByRole('button', { name: 'Previous month' }));
    await waitFor(() => {
      expect(getMonthlyActivityTrend).toHaveBeenCalledTimes(2);
      expect(screen.getByText(/Peak \(4\)/i)).toBeInTheDocument();
    });
  });

  it('opens incomplete profiles modal and closes with Escape', async () => {
    listIncompleteStudents.mockResolvedValueOnce({
      total_incomplete: 1,
      students: [
        {
          id: 'u-inc',
          full_name: 'Bob Pending',
          email: 'bob@example.com',
          reg_number: null,
          created_at: '2026-06-10T10:00:00Z',
          last_login_at: null,
        },
      ],
    });

    render(<AdminDashboard />);
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /View Incomplete \(2\)/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /View Incomplete \(2\)/i }));
    await waitFor(() => {
      expect(screen.getByText('Bob Pending')).toBeInTheDocument();
    });

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => {
      expect(screen.queryByText('Incomplete Profile Students')).not.toBeInTheDocument();
    });
  });

  it('shows student profile error inside modal and closes on Escape', async () => {
    getAdminStudentDetail.mockRejectedValueOnce({
      response: { data: { detail: 'Student record missing' } },
    });

    render(<AdminDashboard />);
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Student Details' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Student Details' }));
    fireEvent.click(screen.getByRole('button', { name: 'View Profile' }));

    await waitFor(() => {
      expect(screen.getByText('Student record missing')).toBeInTheDocument();
    });

    fireEvent.keyDown(window, { key: 'Escape' });
    await waitFor(() => {
      expect(screen.queryByText('Student record missing')).not.toBeInTheDocument();
    });
  });

  it('supports one-click preview CSV export without saving', async () => {
    exportAdminShortlistPreviewCsv.mockResolvedValueOnce();

    render(<AdminDashboard />);
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Shortlisting' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'Shortlisting' }));
    fireEvent.click(screen.getByRole('button', { name: 'Export CSV' }));

    await waitFor(() => {
      expect(exportAdminShortlistPreviewCsv).toHaveBeenCalledTimes(1);
    });
  });

  it('supports viewing, renaming, and deleting saved shortlists in history', async () => {
    getAdminShortlistDetail.mockResolvedValueOnce({
      shortlisting: sampleOverview.recent_shortlistings[0],
      eligible_students: sampleStudents.students,
      ineligible_count: 1,
      deleted_count: 2,
    });
    renameAdminShortlist.mockResolvedValueOnce({
      ...sampleOverview.recent_shortlistings[0],
      title: 'Renamed Drive',
    });
    deleteAdminShortlist.mockResolvedValueOnce();
    vi.spyOn(window, 'confirm').mockReturnValueOnce(true);

    render(<AdminDashboard />);
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'All History' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: 'All History' }));
    fireEvent.click(screen.getByRole('button', { name: 'View' }));

    await waitFor(() => {
      expect(screen.getByText('Currently Eligible')).toBeInTheDocument();
      expect(screen.getByText('No Longer Eligible')).toBeInTheDocument();
      expect(screen.getByText('Deleted Accounts')).toBeInTheDocument();
    });

    fireEvent.keyDown(window, { key: 'Escape' });

    fireEvent.click(screen.getByRole('button', { name: 'Rename' }));
    fireEvent.change(screen.getByLabelText('New shortlist title'), {
      target: { value: 'Renamed Drive' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => {
      expect(renameAdminShortlist).toHaveBeenCalledWith('sl-1', 'Renamed Drive');
    });

    fireEvent.click(screen.getByRole('button', { name: 'Delete shortlist Campus Drive 1' }));
    await waitFor(() => {
      expect(deleteAdminShortlist).toHaveBeenCalledWith('sl-1');
    });
  });
});
