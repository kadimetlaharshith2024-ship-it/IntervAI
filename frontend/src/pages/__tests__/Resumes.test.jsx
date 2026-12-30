import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import Resumes from '../Resumes';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
  Link: ({ children, to }) => <a href={to}>{children}</a>,
}));

vi.mock('../../api/resumes', () => ({
  listResumes: vi.fn(),
  deleteResume: vi.fn(),
}));

import { listResumes, deleteResume } from '../../api/resumes';

describe('Resumes Page - Resume Deletion UX Flow', () => {
  const sampleResumes = [
    {
      id: 'res-uuid-1234',
      filename: 'john_doe_lead_dev.pdf',
      character_count: 3200,
      created_at: '2026-10-30T10:00:00Z',
      raw_text_preview: 'Experienced Senior Engineer in Python and React.',
      detected_sections: {
        skills: true,
        experience: true,
        projects: true,
        education: true,
        certifications: false,
        achievements: false,
      },
    },
  ];

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders resume list with a Delete action button on each card', async () => {
    listResumes.mockResolvedValueOnce(sampleResumes);

    render(<Resumes />);

    await waitFor(() => {
      expect(screen.getByText('john_doe_lead_dev.pdf')).toBeInTheDocument();
    });

    const deleteBtn = screen.getByRole('button', { name: /delete/i });
    expect(deleteBtn).toBeInTheDocument();
  });

  it('opens confirmation modal with resume details when Delete is clicked', async () => {
    listResumes.mockResolvedValueOnce(sampleResumes);

    render(<Resumes />);

    await waitFor(() => {
      expect(screen.getByText('john_doe_lead_dev.pdf')).toBeInTheDocument();
    });

    const deleteBtn = screen.getByRole('button', { name: /delete/i });
    fireEvent.click(deleteBtn);

    // Modal title and confirmation text
    expect(screen.getByText('Delete Resume Document')).toBeInTheDocument();
    expect(screen.getByText(/Permanent Deletion Warning/i)).toBeInTheDocument();
    expect(screen.getByText(/"john_doe_lead_dev.pdf"/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /confirm delete/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /cancel/i })).toBeInTheDocument();
  });

  it('dismisses modal without deleting when Cancel is clicked', async () => {
    listResumes.mockResolvedValueOnce(sampleResumes);

    render(<Resumes />);

    await waitFor(() => {
      expect(screen.getByText('john_doe_lead_dev.pdf')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /delete/i }));
    expect(screen.getByText('Delete Resume Document')).toBeInTheDocument();

    const cancelBtn = screen.getByRole('button', { name: /cancel/i });
    fireEvent.click(cancelBtn);

    expect(screen.queryByText('Delete Resume Document')).not.toBeInTheDocument();
    expect(deleteResume).not.toHaveBeenCalled();
  });

  it('calls deleteResume and refreshes list upon confirming deletion', async () => {
    listResumes.mockResolvedValueOnce(sampleResumes);
    deleteResume.mockResolvedValueOnce({
      status: 'success',
      message: 'Resume deleted successfully.',
    });
    listResumes.mockResolvedValueOnce([]); // Empty list after deletion

    render(<Resumes />);

    await waitFor(() => {
      expect(screen.getByText('john_doe_lead_dev.pdf')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /delete/i }));

    const confirmDeleteBtn = screen.getByRole('button', { name: /confirm delete/i });
    fireEvent.click(confirmDeleteBtn);

    await waitFor(() => {
      expect(deleteResume).toHaveBeenCalledWith('res-uuid-1234');
    });

    await waitFor(() => {
      expect(screen.getByText(/and its interview history have been permanently deleted/i)).toBeInTheDocument();
    });

    // Check listResumes was called to refresh
    expect(listResumes).toHaveBeenCalledTimes(2);
  });
});
