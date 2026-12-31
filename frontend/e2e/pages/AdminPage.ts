import { expect, Locator, Page } from '@playwright/test'
import { BasePage } from './BasePage'

export class AdminPage extends BasePage {
  readonly adminTokenButton: Locator
  readonly tokenModalTitle: Locator
  readonly tokenInput: Locator
  readonly saveTokenButton: Locator
  readonly catalogLink: Locator
  readonly dashboardHeading: Locator

  constructor(page: Page) {
    super(page)
    this.adminTokenButton = page.getByRole('button', { name: /Admin Active/i })
    this.tokenModalTitle = page.getByRole('heading', { name: 'Cấu hình Admin Token' })
    this.tokenInput = page.getByPlaceholder('Nhập ADMIN_TOKEN...')
    this.saveTokenButton = page.getByRole('button', { name: 'Lưu & Tải lại' })
    this.catalogLink = page.getByRole('link', { name: 'Danh mục luật' })
    this.dashboardHeading = page.getByText('Dashboard Tổng quan & Giám sát Hoạt động')
  }

  async open(): Promise<void> {
    await this.gotoPath('/admin')
    await expect(this.dashboardHeading).toBeVisible()
  }

  async openAndSaveTokenModal(token: string): Promise<void> {
    if (await this.tokenModalTitle.isHidden()) {
      await this.adminTokenButton.click()
    }
    await expect(this.tokenModalTitle).toBeVisible()
    await this.tokenInput.fill(token)
    await Promise.all([
      this.page.waitForEvent('load'),
      this.saveTokenButton.click(),
    ])
    await expect(this.dashboardHeading).toBeVisible()
    const saved = await this.page.evaluate(() => localStorage.getItem('legalvn_admin_token'))
    expect(saved).toBe(token)
  }

  async navigateToCatalog(): Promise<void> {
    await expect(this.catalogLink).toBeVisible()
    await this.catalogLink.click()
    await this.expectUrlContains('/admin/catalog')
  }
}
