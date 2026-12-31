import { expect, Locator, Page } from '@playwright/test'
import { BasePage } from './BasePage'

export type CalculatorTab =
  | '1. Bồi thường đuổi việc trái luật'
  | '2. Thuế TNCN & Lương Gross → Net'
  | '3. Bảo hiểm xã hội 1 lần'
  | '4. Chia thừa kế theo pháp luật'

export class CalculatorsPage extends BasePage {
  readonly submitButton: Locator
  readonly resultBanner: Locator
  readonly errorBanner: Locator

  constructor(page: Page) {
    super(page)
    this.submitButton = page.getByRole('button', { name: 'Tính toán ngay' })
    this.resultBanner = page.locator('div.bg-gradient-to-r.from-blue-600.to-indigo-600')
    this.errorBanner = page.locator('form div.bg-red-50')
  }

  async open(): Promise<void> {
    await this.gotoPath('/tools/calculators')
    await expect(this.submitButton).toBeVisible()
  }

  async selectTab(label: CalculatorTab): Promise<void> {
    await this.page.getByRole('button', { name: label }).click()
  }

  pitGrossInput(): Locator {
    return this.page.getByPlaceholder('30.000.000')
  }

  pitDependentsInput(): Locator {
    return this.page.getByPlaceholder('0')
  }

  severanceSalaryInput(): Locator {
    return this.page.getByPlaceholder('15.000.000')
  }

  inheritanceEstateInput(): Locator {
    return this.page.getByPlaceholder('4.000.000.000')
  }

  async calculate(): Promise<void> {
    await this.submitButton.click()
  }

  async expectResultVisible(): Promise<void> {
    await expect(this.resultBanner).toBeVisible()
  }

  async expectValidationError(partialText: string): Promise<void> {
    await expect(this.errorBanner).toBeVisible()
    await expect(this.errorBanner).toContainText(partialText)
  }
}
