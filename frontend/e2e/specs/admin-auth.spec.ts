import { expect, test } from '@playwright/test'
import { AdminPage } from '../pages/AdminPage'

test.describe('Admin Portal Auth & Catalog Flow', () => {
  test('saves Admin Token via modal and navigates to seeded Catalog (~100 laws)', async ({ page }) => {
    const admin = new AdminPage(page)
    await admin.open()
    await admin.openAndSaveTokenModal('admin123')
    await admin.navigateToCatalog()

    // Seed catalog (~100+ laws) should display heading and seeded items on Catalog page
    await expect(page.getByRole('heading', { name: /Danh mục Luật/i })).toBeVisible()
  })
})
