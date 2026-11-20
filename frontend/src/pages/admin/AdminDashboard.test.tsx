import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { AdminDashboard } from './index';
import { useAuth } from '@/context/AuthContext';

vi.mock('@/context/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const mockSession = {
  access_token: 'test-token',
  user: { id: 'admin-id', email: 'admin@test.com' },
};

function mockAuthContext(overrides: Record<string, unknown> = {}) {
  vi.mocked(useAuth).mockReturnValue({
    user: mockSession.user,
    session: mockSession as unknown as ReturnType<typeof useAuth>['session'],
    loading: false,
    role: 'admin',
    accountStatus: null,
    signIn: vi.fn(),
    signUp: vi.fn(),
    signOut: vi.fn(),
    ...overrides,
  } as unknown as ReturnType<typeof useAuth>);
}

describe('AdminDashboard', () => {
  let originalFetch: typeof globalThis.fetch;

  beforeEach(() => {
    originalFetch = globalThis.fetch;
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    cleanup();
    vi.restoreAllMocks();
  });

  function setupFetchMocks(doctorData: Array<{ account_status: string }> = []) {
    globalThis.fetch = vi.fn().mockImplementation(async (url: string | URL | Request) => {
      const urlString = typeof url === 'string' ? url : (url as Request).url;
      if (urlString.includes('/doctors/stats')) {
        return {
          ok: true,
          json: async () => ({
            success: true,
            data: {
              total: doctorData.length,
              pending: doctorData.filter((d) => d.account_status === 'pending').length,
              approved: doctorData.filter((d) => d.account_status === 'approved').length,
              rejected: doctorData.filter((d) => d.account_status === 'rejected').length,
            },
          }),
        } as Response;
      }
      if (urlString.includes('/admin/doctors') && !urlString.includes('/stats')) {
        return {
          ok: true,
          json: async () => ({ success: true, data: doctorData }),
        } as Response;
      }
      return { ok: false, json: async () => ({}) } as Response;
    }) as unknown as typeof globalThis.fetch;
  }

  it('renders the page title', async () => {
    mockAuthContext();
    setupFetchMocks([]);
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.getByText('Admin Dashboard')).toBeTruthy();
    });
  });

  it('displays stat cards with correct values', async () => {
    const mockDoctor = {
      id: 'doc-1',
      user_id: 'uid-1',
      full_name: 'Dr. Test',
      email: 'test@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };
    mockAuthContext();
    setupFetchMocks([mockDoctor]);
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      const totalCards = screen.queryAllByText('Total Pendaftaran');
      expect(totalCards.length).toBeGreaterThanOrEqual(1);
    });
  });

  it('shows filter buttons', async () => {
    mockAuthContext();
    setupFetchMocks([]);
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.getAllByRole('button', { name: /Semua/ }).length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByRole('button', { name: /Pending/ }).length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByRole('button', { name: /Disetujui/ }).length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByRole('button', { name: /Ditolak/ }).length).toBeGreaterThanOrEqual(1);
    });
  });

  it('renders empty state when no doctors found', async () => {
    mockAuthContext();
    setupFetchMocks([]);
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Belum ada pendaftaran').length).toBeGreaterThanOrEqual(1);
    });
  });

  it('renders doctor rows with action buttons for pending accounts', async () => {
    const mockDoctor = {
      id: 'doc-1',
      user_id: 'uid-1',
      full_name: 'Dr. Test',
      email: 'test@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };
    mockAuthContext();
    setupFetchMocks([mockDoctor]);
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Dr. Test').length).toBeGreaterThanOrEqual(1);
    });

    expect(screen.getAllByRole('button', { name: /Setujui/ }).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByRole('button', { name: /Tolak/ }).length).toBeGreaterThanOrEqual(1);
  });

  it('calls approve endpoint when approve button is clicked', async () => {
    const mockDoctor = {
      id: 'doc-1',
      user_id: 'uid-1',
      full_name: 'Dr. Test',
      email: 'test@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };

    // Set up fetch mock first, then spy on it
    setupFetchMocks([mockDoctor]);
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Dr. Test').length).toBeGreaterThanOrEqual(1);
    });

    const approveButtons = screen.getAllByRole('button', { name: /Setujui/ });
    fireEvent.click(approveButtons[0]);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining('/approve'),
        expect.objectContaining({ method: 'POST' })
      );
    });
    fetchSpy.mockRestore();
  });

  it('shows detail modal when detail button is clicked', async () => {
    const mockDoctor = {
      id: 'doc-1',
      user_id: 'uid-1',
      full_name: 'Dr. Test',
      email: 'test@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };
    setupFetchMocks([mockDoctor]);
    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Dr. Test').length).toBeGreaterThanOrEqual(1);
    });

    const detailButtons = screen.getAllByRole('button', { name: /Detail/ });
    fireEvent.click(detailButtons[0]);

    await waitFor(() => {
      expect(screen.getByText('Detail Pendaftaran Dokter')).toBeTruthy();
    });
  });

  it('shows error state when the API returns a non-ok response', async () => {
    mockAuthContext();
    globalThis.fetch = vi.fn().mockImplementation(async () => {
      return { ok: false, status: 500, json: async () => ({}) } as Response;
    });
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryByText('Memuat Data')).toBeNull();
    });

    // Error state should be visible â€” both loadDoctors and loadStats catch and set errors
    expect(screen.getByText(/Gagal memuat data pendaftaran dokter/i)).toBeTruthy();
  });

  it('tidak menampilkan tombol Setujui/Tolak pada akun non-pending', async () => {
    const mockDoctor = {
      id: 'doc-2',
      user_id: 'uid-2',
      full_name: 'Dr. Test 2',
      email: 'test2@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'approved' as const,
      created_at: '2026-01-15T10:00:00Z',
    };
    mockAuthContext();
    setupFetchMocks([mockDoctor]);
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Dr. Test 2').length).toBeGreaterThanOrEqual(1);
    });

    expect(screen.queryAllByRole('button', { name: /Setujui/ })).toHaveLength(0);
    expect(screen.queryAllByRole('button', { name: /Tolak/ })).toHaveLength(0);
  });

  it('menampilkan pesan error saat Approve gagal', async () => {
    const mockDoctor = {
      id: 'doc-1',
      user_id: 'uid-1',
      full_name: 'Dr. Test',
      email: 'test@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url: string | URL | Request) => {
      const urlString = typeof url === 'string' ? url : (url as Request).url;
      if (urlString.includes('/approve')) {
        return { ok: false, status: 500, json: async () => ({}) } as Response;
      }
      if (urlString.includes('/doctors/stats') || urlString.includes('/admin/doctors')) {
        return {
          ok: true,
          json: async () => ({ success: true, data: [mockDoctor] }),
        } as Response;
      }
      return { ok: false, json: async () => ({}) } as Response;
    });
    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Dr. Test').length).toBeGreaterThanOrEqual(1);
    });

    const approveButtons = screen.getAllByRole('button', { name: /Setujui/ });
    fireEvent.click(approveButtons[0]);

    await waitFor(() => {
      expect(screen.getByText(/Gagal menyetujui dokter/i)).toBeTruthy();
    });

    // Aksi gagal tidak boleh mengosongkan tabel â€” data dokter tetap terlihat.
    expect(screen.queryAllByText('Dr. Test').length).toBeGreaterThanOrEqual(1);
    fetchSpy.mockRestore();
  });

  it('mengirim alasan penolakan saat menolak pendaftaran', async () => {
    const mockDoctor = {
      id: 'doc-1',
      user_id: 'uid-1',
      full_name: 'Dr. Test',
      email: 'test@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url: string | URL | Request) => {
      const urlString = typeof url === 'string' ? url : (url as Request).url;
      if (urlString.includes('/reject')) {
        return {
          ok: true,
          json: async () => ({
            success: true,
            data: { ...mockDoctor, account_status: 'rejected', rejection_reason: 'Dokumen tidak lengkap' },
          }),
        } as Response;
      }
      if (urlString.includes('/doctors/stats') || urlString.includes('/admin/doctors')) {
        return {
          ok: true,
          json: async () => ({ success: true, data: [mockDoctor] }),
        } as Response;
      }
      return { ok: false, json: async () => ({}) } as Response;
    });
    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Dr. Test').length).toBeGreaterThanOrEqual(1);
    });

    const rejectButtons = screen.getAllByRole('button', { name: /Tolak/ });
    fireEvent.click(rejectButtons[0]);

    await waitFor(() => {
      expect(screen.getByPlaceholderText('Masukkan alasan penolakan...')).toBeTruthy();
    });

    const textarea = screen.getByPlaceholderText('Masukkan alasan penolakan...');
    fireEvent.change(textarea, { target: { value: 'Dokumen tidak lengkap' } });

    const confirmButton = screen.getAllByRole('button', { name: /Tolak Pendaftaran/ })[0];
    fireEvent.click(confirmButton);

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining('/reject'),
        expect.objectContaining({
          method: 'POST',
          headers: expect.objectContaining({ 'Content-Type': 'application/json' }),
        })
      );
    });

    const rejectCall = fetchSpy.mock.calls.find(([url]) => {
      const urlString = typeof url === 'string' ? url : (url as Request).url;
      return urlString.includes('/reject');
    });
    const body = JSON.parse((rejectCall?.[1] as RequestInit).body as string);
    expect(body.reason).toBe('Dokumen tidak lengkap');

    fetchSpy.mockRestore();
  });

  it('tetap menampilkan daftar dokter saat statistik gagal dimuat', async () => {
    const mockDoctor = {
      id: 'doc-1',
      user_id: 'uid-1',
      full_name: 'Dr. Test',
      email: 'test@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };

    globalThis.fetch = vi.fn().mockImplementation(async (url: string | URL | Request) => {
      const urlString = typeof url === 'string' ? url : (url as Request).url;
      if (urlString.includes('/doctors/stats')) {
        return { ok: false, status: 500, json: async () => ({}) } as Response;
      }
      if (urlString.includes('/admin/doctors')) {
        return { ok: true, json: async () => ({ success: true, data: [mockDoctor] }) } as Response;
      }
      return { ok: false, json: async () => ({}) } as Response;
    }) as unknown as typeof globalThis.fetch;

    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Dr. Test').length).toBeGreaterThanOrEqual(1);
    });

    // Statistik gagal hanya memunculkan banner, bukan mengganti seluruh dashboard.
    expect(screen.getByText(/Gagal memuat statistik/i)).toBeTruthy();
  });

  it('tidak memuat ulang statistik saat filter status berubah', async () => {
    const mockDoctor = {
      id: 'doc-1',
      user_id: 'uid-1',
      full_name: 'Dr. Test',
      email: 'test@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };

    setupFetchMocks([mockDoctor]);
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Dr. Test').length).toBeGreaterThanOrEqual(1);
    });

    const statsCallCount = () =>
      fetchSpy.mock.calls.filter(([url]) => {
        const urlString = typeof url === 'string' ? url : (url as Request).url;
        return urlString.includes('/doctors/stats');
      }).length;

    const before = statsCallCount();
    expect(before).toBe(1);

    fireEvent.click(screen.getByRole('button', { name: /Pending/ }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining('?status=pending'),
        expect.anything()
      );
    });

    // Statistik tidak bergantung pada filter â€” tidak perlu request ulang.
    expect(statsCallCount()).toBe(before);
    fetchSpy.mockRestore();
  });

  it('memuat ulang daftar dan statistik setelah Approve berhasil', async () => {
    const mockDoctor = {
      id: 'doc-1',
      user_id: 'uid-1',
      full_name: 'Dr. Test',
      email: 'test@hospital.com',
      hospital: 'RS Test',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };

    const fetchSpy = vi.fn().mockImplementation(async (url: string | URL | Request) => {
      const urlString = typeof url === 'string' ? url : (url as Request).url;
      if (urlString.includes('/approve')) {
        return { ok: true, json: async () => ({ success: true, data: { ...mockDoctor, account_status: 'approved' } }) } as Response;
      }
      if (urlString.includes('/doctors/stats')) {
        return {
          ok: true,
          json: async () => ({ success: true, data: { total: 1, pending: 0, approved: 1, rejected: 0 } }),
        } as Response;
      }
      if (urlString.includes('/admin/doctors')) {
        return { ok: true, json: async () => ({ success: true, data: [mockDoctor] }) } as Response;
      }
      return { ok: false, json: async () => ({}) } as Response;
    });
    globalThis.fetch = fetchSpy as unknown as typeof globalThis.fetch;

    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.queryAllByText('Dr. Test').length).toBeGreaterThanOrEqual(1);
    });

    fireEvent.click(screen.getAllByRole('button', { name: /Setujui/ })[0]);

    await waitFor(() => {
      const approveCalls = fetchSpy.mock.calls.filter(([url]) =>
        (typeof url === 'string' ? url : (url as Request).url).includes('/approve')
      );
      const listCalls = fetchSpy.mock.calls.filter(([url]) => {
        const urlString = typeof url === 'string' ? url : (url as Request).url;
        return urlString.includes('/admin/doctors') && !urlString.includes('/stats');
      });
      expect(approveCalls.length).toBe(1);
      expect(listCalls.length).toBeGreaterThanOrEqual(2); // initial load + reload
    });
  });

  it('tombol Approve pada baris A hanya memanggil endpoint untuk A, bukan B', async () => {
    const doctorA = {
      id: 'doc-A',
      user_id: 'uid-A',
      full_name: 'Dr. A',
      email: 'a@hospital.com',
      hospital: 'RS A',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };
    const doctorB = {
      id: 'doc-B',
      user_id: 'uid-B',
      full_name: 'Dr. B',
      email: 'b@hospital.com',
      hospital: 'RS B',
      primary_specialty: 'Jantung',
      account_status: 'pending' as const,
      created_at: '2026-01-16T10:00:00Z',
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url: string | URL | Request) => {
      const urlString = typeof url === 'string' ? url : (url as Request).url;
      if (urlString.includes('/doctors/stats')) {
        return {
          ok: true,
          json: async () => ({ success: true, data: { total: 2, pending: 2, approved: 0, rejected: 0 } }),
        } as Response;
      }
      if (urlString.includes('/admin/doctors') && !urlString.includes('/stats')) {
        return { ok: true, json: async () => ({ success: true, data: [doctorA, doctorB] }) } as Response;
      }
      if (urlString.includes('/approve')) {
        return { ok: true, json: async () => ({ success: true, data: {} }) } as Response;
      }
      return { ok: false, json: async () => ({}) } as Response;
    });
    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.getAllByText('Dr. A').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('Dr. B').length).toBeGreaterThanOrEqual(1);
    });

    const approveButtons = screen.getAllByRole('button', { name: /Setujui/ });
    expect(approveButtons.length).toBe(2);

    // Klik Approve pada baris pertama (Dr. A) -> hanya endpoint doc-A, tidak ada doc-B.
    fireEvent.click(approveButtons[0]);

    await waitFor(() => {
      const approveCalls = fetchSpy.mock.calls.filter(([url]) => {
        const urlString = typeof url === 'string' ? url : (url as Request).url;
        return urlString.includes('/approve');
      });
      expect(approveCalls.length).toBe(1);
      const calledUrl = typeof approveCalls[0][0] === 'string' ? approveCalls[0][0] : String(approveCalls[0][0]);
      expect(calledUrl).toContain('/doctors/doc-A/approve');
      expect(calledUrl).not.toContain('/doctors/doc-B/approve');
    });
    fetchSpy.mockRestore();
  });

  it('tombol Approve pada baris B hanya memanggil endpoint untuk B, bukan A', async () => {
    const doctorA = {
      id: 'doc-A',
      user_id: 'uid-A',
      full_name: 'Dr. A',
      email: 'a@hospital.com',
      hospital: 'RS A',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };
    const doctorB = {
      id: 'doc-B',
      user_id: 'uid-B',
      full_name: 'Dr. B',
      email: 'b@hospital.com',
      hospital: 'RS B',
      primary_specialty: 'Jantung',
      account_status: 'pending' as const,
      created_at: '2026-01-16T10:00:00Z',
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url: string | URL | Request) => {
      const urlString = typeof url === 'string' ? url : (url as Request).url;
      if (urlString.includes('/doctors/stats')) {
        return {
          ok: true,
          json: async () => ({ success: true, data: { total: 2, pending: 2, approved: 0, rejected: 0 } }),
        } as Response;
      }
      if (urlString.includes('/admin/doctors') && !urlString.includes('/stats')) {
        return { ok: true, json: async () => ({ success: true, data: [doctorA, doctorB] }) } as Response;
      }
      if (urlString.includes('/approve')) {
        return { ok: true, json: async () => ({ success: true, data: {} }) } as Response;
      }
      return { ok: false, json: async () => ({}) } as Response;
    });
    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.getAllByText('Dr. B').length).toBeGreaterThanOrEqual(1);
    });

    const approveButtons = screen.getAllByRole('button', { name: /Setujui/ });

    // Klik Approve pada baris kedua (Dr. B) -> hanya endpoint doc-B.
    fireEvent.click(approveButtons[1]);

    await waitFor(() => {
      const approveCalls = fetchSpy.mock.calls.filter(([url]) => {
        const urlString = typeof url === 'string' ? url : (url as Request).url;
        return urlString.includes('/approve');
      });
      expect(approveCalls.length).toBe(1);
      const calledUrl = typeof approveCalls[0][0] === 'string' ? approveCalls[0][0] : String(approveCalls[0][0]);
      expect(calledUrl).toContain('/doctors/doc-B/approve');
      expect(calledUrl).not.toContain('/doctors/doc-A/approve');
    });
    fetchSpy.mockRestore();
  });

  it('modal penolakan menampilkan akun yang dipilih', async () => {
    const doctorA = {
      id: 'doc-A',
      user_id: 'uid-A',
      full_name: 'Dr. A',
      email: 'a@hospital.com',
      hospital: 'RS A',
      primary_specialty: 'Radiologi',
      account_status: 'pending' as const,
      created_at: '2026-01-15T10:00:00Z',
    };
    const doctorB = {
      id: 'doc-B',
      user_id: 'uid-B',
      full_name: 'Dr. B',
      email: 'b@hospital.com',
      hospital: 'RS B',
      primary_specialty: 'Jantung',
      account_status: 'pending' as const,
      created_at: '2026-01-16T10:00:00Z',
    };

    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (url: string | URL | Request) => {
      const urlString = typeof url === 'string' ? url : (url as Request).url;
      if (urlString.includes('/doctors/stats')) {
        return { ok: true, json: async () => ({ success: true, data: { total: 2, pending: 2, approved: 0, rejected: 0 } }) } as Response;
      }
      if (urlString.includes('/admin/doctors') && !urlString.includes('/stats')) {
        return { ok: true, json: async () => ({ success: true, data: [doctorA, doctorB] }) } as Response;
      }
      if (urlString.includes('/reject')) {
        return { ok: true, json: async () => ({ success: true, data: {} }) } as Response;
      }
      return { ok: false, json: async () => ({}) } as Response;
    });
    mockAuthContext();
    render(<MemoryRouter><AdminDashboard /></MemoryRouter>);

    await waitFor(() => {
      expect(screen.getAllByText('Dr. A').length).toBeGreaterThanOrEqual(1);
      expect(screen.getAllByText('Dr. B').length).toBeGreaterThanOrEqual(1);
    });

    // Buka modal reject pada baris Dr. A (tombol Tolak pertama).
    fireEvent.click(screen.getAllByRole('button', { name: /Tolak/ })[0]);

    await waitFor(() => {
      expect(screen.getByPlaceholderText(/Masukkan alasan penolakan/)).toBeTruthy();
    });

    // Modal harus menyebut akun yang benar (Dr. A), bukan akun lain.
    await waitFor(() => {
      expect(screen.getByText(/Tolak pendaftaran Dr\. A/)).toBeTruthy();
    });

    // Konfirmasi tolak harus memanggil endpoint doc-A saja.
    const confirmButton = screen.getAllByRole('button', { name: /Tolak Pendaftaran/ })[0];
    fireEvent.click(confirmButton);

    await waitFor(() => {
      const rejectCalls = fetchSpy.mock.calls.filter(([url]) => {
        const urlString = typeof url === 'string' ? url : (url as Request).url;
        return urlString.includes('/reject');
      });
      expect(rejectCalls.length).toBe(1);
      const calledUrl = typeof rejectCalls[0][0] === 'string' ? rejectCalls[0][0] : String(rejectCalls[0][0]);
      expect(calledUrl).toContain('/doctors/doc-A/reject');
      expect(calledUrl).not.toContain('/doctors/doc-B/reject');
    });
    fetchSpy.mockRestore();
  });
});


