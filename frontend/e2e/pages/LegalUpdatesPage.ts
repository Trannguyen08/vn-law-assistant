import { expect, Locator, Page } from '@playwright/test'
import { BasePage } from './BasePage'

export class LegalUpdatesPage extends BasePage {
  readonly searchInput: Locator

  constructor(page: Page) {
    super(page)
    this.searchInput = page.getByPlaceholder(/Tìm theo tên văn bản/i)
  }

  async open(): Promise<void> {
    await this.gotoPath('/updates')
    await expect(this.searchInput).toBeVisible()
  }

  async selectCategory(label: string): Promise<void> {
    await this.page.getByRole('button', { name: label }).click()
  }

  async search(keyword: string): Promise<void> {
    await this.searchInput.fill(keyword)
  }
}
