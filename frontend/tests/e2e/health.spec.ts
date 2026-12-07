import { expect, test } from '@playwright/test';

test('disabled workflow is reported honestly (synthetic network fixtures)', async ({ page }) => {
  await page.route('**/api/v1/auth/login', route => route.fulfill({json: {access_token:'fixture', expires_at:'2030-01-01T00:00:00Z', user:{id:'demo',username:'doctor',display_name:'Demo Doctor (Dr. Hana)',role:'doctor',patient_id:null,timezone:'UTC'}}}));
  await page.route('**/api/v1/doctor/patients', route => route.fulfill({json:{items:[],next_cursor:null}}));
  await page.route('**/api/v1/demo/workflow/status', route => route.fulfill({status:404,json:{detail:'Not found'}}));
  await page.goto('/'); await expect(page.getByText(/Academic prototype • Synthetic data • Not for clinical use/).first()).toBeVisible();
  await page.getByLabel('Username').fill('doctor'); await page.getByLabel('Password').fill('synthetic-password'); await page.getByRole('button',{name:/Sign in/}).click();
  await expect(page.getByText('Welcome back, Dr. Hana')).toBeVisible(); await page.getByRole('button',{name:/AI Follow-up/}).click();
  await expect(page.getByText(/Workflow API unavailable/)).toBeVisible();
});

test('real backend: doctor executes, approves and patient sees persisted follow-up', async ({page}) => {
  const password = process.env['DEMO_E2E_PASSWORD']; test.skip(!password,'Set DEMO_E2E_PASSWORD and run an enabled, seeded synthetic backend to execute live integration.');
  await page.goto('/'); await page.getByLabel('Username').fill('demo_doctor'); await page.getByLabel('Password').fill(password!); await page.getByRole('button',{name:/Sign in/}).click();
  await page.getByRole('button',{name:'Patients',exact:true}).click(); await page.getByRole('button',{name:/Sara/}).click(); await page.getByRole('button',{name:/AI Follow-up/}).click();
  await expect(page.getByText(/general runtime rules not activated/)).toBeVisible();
  const verified = page.getByRole('checkbox',{name:/report_a_clean.pdf.*verified/}); await verified.check();
  await page.getByRole('button',{name:'Create and execute run →'}).click(); await expect(page.getByRole('heading',{name:'Grounded draft'})).toBeVisible(); await expect(page.getByText('No demo review prompts triggered.')).toBeVisible(); await expect(page.getByText(/Actual review item count/)).toHaveText('Actual review item count: 0');
  await expect(page.getByText(/Provider:.*deterministic_fallback/)).toBeVisible(); await expect(page.getByRole('heading',{name:'Observation comparisons'})).toBeVisible(); await expect(page.getByRole('heading',{name:'Actual execution trace'})).toBeVisible();
  await page.getByRole('button',{name:'Record doctor decision'}).click(); await expect(page.getByText('Doctor-approved final summary')).toBeVisible(); await expect(page.getByText('No demo review prompts triggered.')).toBeVisible();
  await page.getByRole('button',{name:'Sign out'}).click(); await page.getByLabel('Username').fill('demo_patient_a'); await page.getByLabel('Password').fill(password!); await page.getByRole('button',{name:/Sign in/}).click();
  await page.getByRole('button',{name:/Follow-up Tasks/i}).click(); await expect(page.getByRole('heading',{name:'Approved follow-up summaries'})).toBeVisible(); await expect(page.getByText('approved_grounded_draft').first()).toBeVisible();
  const complete = page.getByRole('button',{name:'Mark completed'}).first(); await complete.click(); await expect(page.locator('.status').filter({hasText:'completed'}).first()).toBeVisible(); await page.reload(); await page.getByLabel('Username').fill('demo_patient_a'); await page.getByLabel('Password').fill(password!); await page.getByRole('button',{name:/Sign in/}).click(); await page.getByRole('button',{name:/Follow-up Tasks/i}).click(); await expect(page.locator('.status').filter({hasText:'completed'}).first()).toBeVisible(); await expect(page.getByText('approved_grounded_draft').first()).toBeVisible();
});


test('real backend: changed case edit and blocked case readiness', async ({page}) => {
  const password=process.env['DEMO_E2E_PASSWORD']; test.skip(!password,'Requires isolated seeded backend and demo password.');
  await page.goto('/'); await page.getByLabel('Username').fill('demo_doctor'); await page.getByLabel('Password').fill(password!); await page.getByRole('button',{name:/Sign in/}).click();
  await page.getByRole('button',{name:'Patients',exact:true}).click(); await page.getByRole('button',{name:/Omar/}).click(); await page.getByRole('button',{name:'AI Follow-up'}).click();
  await page.getByRole('checkbox',{name:/report_b_glucose.pdf.*verified/}).check(); await page.getByRole('button',{name:'Create and execute run →'}).click();
  await expect(page.getByText('deterministic_fallback').first()).toBeVisible(); await expect(page.getByRole('cell',{name:'146',exact:false}).first()).toBeVisible(); await expect(page.getByText(/Actual review item count/)).toHaveText('Actual review item count: 1'); await expect(page.getByText(/DR-005 · change to review/)).toBeVisible(); await expect(page.getByText(/differs from the previous recorded value by 12 mmHg \(self-reported\)/)).toBeVisible();
  await page.getByRole('combobox',{name:'Decision',exact:true}).selectOption('edit'); await page.getByLabel('Edited summary').fill('Synthetic demonstration summary reviewed and edited by the doctor.'); await page.getByRole('button',{name:'Record doctor decision'}).click(); await expect(page.getByText('Doctor-approved final summary')).toBeVisible(); await expect(page.getByText(/DR-005 · change to review/)).toBeVisible(); await page.reload(); await page.getByLabel('Username').fill('demo_doctor'); await page.getByLabel('Password').fill(password!); await page.getByRole('button',{name:/Sign in/}).click(); await page.getByRole('button',{name:'Patients',exact:true}).click(); await page.getByRole('button',{name:/Omar/}).click(); await page.getByRole('button',{name:'AI Follow-up'}).click(); await page.locator('.patient-row').filter({hasText:'completed'}).first().click(); await expect(page.getByText(/DR-005 · change to review/)).toBeVisible();
  await page.getByLabel('Selected patient').selectOption({label:'Nour · DEMO-C-001'}); await expect(page.getByText(/Not selectable:.*active_fact_unverified/)).toBeVisible(); await expect(page.getByRole('button',{name:'Create and execute run →'})).toBeDisabled(); await expect(page.getByRole('heading',{name:'Academic demo review prompts'})).toHaveCount(0); await expect(page.getByRole('heading',{name:'Grounded draft'})).toHaveCount(0);
});
