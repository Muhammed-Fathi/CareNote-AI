import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from '../src/app/App';
afterEach(() => vi.unstubAllGlobals());
it('shows a disabled workflow API honestly using synthetic fetch fixtures', async () => {
  vi.stubGlobal('fetch', vi.fn((path: string) => Promise.resolve(path.endsWith('/status') ? new Response(JSON.stringify({detail:'Not found'}), {status:404}) : new Response(JSON.stringify(path.endsWith('/login') ? {access_token:'fixture',user:{id:'d',display_name:'Demo Doctor',role:'doctor'}} : {items:[],next_cursor:null}),{status:200}))));
  const user = userEvent.setup(); render(<App/>); await user.type(screen.getByLabelText('Username'),'demo_doctor'); await user.type(screen.getByLabelText('Password'),'password123'); await user.click(screen.getByRole('button',{name:/sign in/i}));
  await screen.findByText('Welcome back, Demo Doctor'); expect(screen.queryByRole('button',{name:/check-in/i})).not.toBeInTheDocument(); await user.click(screen.getByRole('button',{name:/Agent workflow/i})); expect(await screen.findByText(/Workflow API unavailable/)).toBeInTheDocument();
});
it('shows login authorization errors from server', async () => {
 vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(JSON.stringify({detail:'Invalid credentials'}),{status:401}))); const user=userEvent.setup(); render(<App/>); await user.type(screen.getByLabelText('Username'),'synthetic'); await user.type(screen.getByLabelText('Password'),'password123'); await user.click(screen.getByRole('button',{name:/sign in/i})); await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Invalid credentials (HTTP 401)'));
});
