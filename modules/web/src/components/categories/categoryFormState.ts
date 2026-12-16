import type { CashflowBucketSlug, CategoryTypeSlug } from "@/lib/categoryTypes";
import type { CategoryCreate, CategoryResponse, CategoryUpdate } from "@/types/domain";

export type CategoryFormState = {
  name: string;
  category_type: CategoryTypeSlug;
  cashflow_bucket: "" | CashflowBucketSlug;
  parent_id: string;
  icon: string;
  color: string;
  is_active: boolean;
};

export function emptyCategoryFormState(
  overrides: Partial<CategoryFormState> = {},
): CategoryFormState {
  return {
    name: "",
    category_type: "expense",
    cashflow_bucket: "",
    parent_id: "",
    icon: "",
    color: "",
    is_active: true,
    ...overrides,
  };
}

export function categoryFormFromResponse(category: CategoryResponse): CategoryFormState {
  return emptyCategoryFormState({
    name: category.name,
    category_type: category.category_type as CategoryTypeSlug,
    cashflow_bucket: (category.cashflow_bucket ?? "") as "" | CashflowBucketSlug,
    parent_id: category.parent_id ?? "",
    icon: category.icon ?? "",
    color: category.color ?? "",
    is_active: category.is_active,
  });
}

export function toCategoryCreate(state: CategoryFormState): CategoryCreate {
  return {
    name: state.name.trim(),
    // API requires `description` on create; CategoryResponse does not round-trip it, so the form omits it.
    description: "",
    category_type: state.category_type,
    cashflow_bucket: state.cashflow_bucket || null,
    parent_id: state.parent_id.trim() || null,
    icon: state.icon.trim() || null,
    color: state.color.trim() || null,
  };
}

export function toCategoryUpdate(state: CategoryFormState): CategoryUpdate {
  return {
    name: state.name.trim(),
    category_type: state.category_type,
    cashflow_bucket: state.cashflow_bucket || null,
    parent_id: state.parent_id.trim() || null,
    icon: state.icon.trim() || null,
    color: state.color.trim() || null,
    is_active: state.is_active,
  };
}

/** True when any advanced field (cashflow bucket, color, icon) holds a value. */
export function hasAdvancedCategoryValues(state: CategoryFormState): boolean {
  return state.cashflow_bucket !== "" || state.color.trim() !== "" || state.icon.trim() !== "";
}
