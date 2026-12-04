import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { toast } from "sonner";

import { createCategory, updateCategory } from "@/api/categories";
import { queryKeys } from "@/api/queryKeys";
import {
  categoryFormFromResponse,
  emptyCategoryFormState,
  hasAdvancedCategoryValues,
  toCategoryCreate,
  toCategoryUpdate,
  type CategoryFormState,
} from "@/components/categories/categoryFormState";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { applyMutationError } from "@/forms/applyMutationError";
import { CATEGORY_SERVER_FIELD_MAP } from "@/forms/fieldMaps";
import { FormField, FormRootError } from "@/forms/FormField";
import { categoryFormSchema } from "@/forms/schemas/category";
import { useLocale } from "@/i18n/LocaleProvider";
import {
  CASHFLOW_BUCKET_LABELS,
  CASHFLOW_BUCKET_SLUGS,
  CATEGORY_TYPE_SLUGS,
} from "@/lib/categoryTypes";
import { isGlobalOrMissingCategoryError } from "@/lib/formatApiError";
import { formatSlugLabel } from "@/lib/formatSlugLabel";
import type { CategoryResponse } from "@/types/domain";

type CategoryFormDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: "create" | "edit";
  category?: CategoryResponse | null;
  /** Parent options for hierarchy (tenant + seed names). */
  parentOptions: CategoryResponse[];
  onGlobalMutationBlocked?: (categoryId: string) => void;
};

type CategoryFormBodyProps = {
  mode: "create" | "edit";
  category?: CategoryResponse | null;
  parentOptions: CategoryResponse[];
  onOpenChange: (open: boolean) => void;
  onGlobalMutationBlocked?: (categoryId: string) => void;
};

function CategoryFormBody({
  mode,
  category,
  parentOptions,
  onOpenChange,
  onGlobalMutationBlocked,
}: CategoryFormBodyProps) {
  const queryClient = useQueryClient();
  const { messages } = useLocale();
  const ct = messages.categories;
  const fm = ct.form;
  const initialState =
    mode === "edit" && category ? categoryFormFromResponse(category) : emptyCategoryFormState();
  const form = useForm<CategoryFormState>({
    resolver: zodResolver(categoryFormSchema),
    defaultValues: initialState,
  });
  // Closed by default on create; opens on edit when an advanced value is already set.
  const [advancedOpen, setAdvancedOpen] = useState(() => hasAdvancedCategoryValues(initialState));

  const mutation = useMutation({
    mutationFn: async (values: CategoryFormState) => {
      if (mode === "create") {
        return createCategory(toCategoryCreate(values));
      }
      if (!category) {
        throw new Error("Missing category");
      }
      return updateCategory(category.id, toCategoryUpdate(values));
    },
    onSuccess: async (saved) => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.categories.lists() });
      await queryClient.invalidateQueries({ queryKey: queryKeys.categories.detail(saved.id) });
      await queryClient.invalidateQueries({ queryKey: queryKeys.reports.all });
      toast.success(mode === "create" ? fm.createdToast : fm.updatedToast);
      onOpenChange(false);
    },
    onError: (err: unknown) => {
      if (mode === "edit" && category && isGlobalOrMissingCategoryError(err)) {
        const message = fm.blockedError;
        form.setError("root", { type: "server", message });
        onGlobalMutationBlocked?.(category.id);
        toast.error(message);
        return;
      }
      applyMutationError(err, {
        setError: form.setError,
        fieldMap: CATEGORY_SERVER_FIELD_MAP,
      });
    },
  });

  const idPrefix = mode === "create" ? "cat-create" : "cat-edit";
  const {
    register,
    setValue,
    formState: { errors },
  } = form;
  const selectedType = useWatch({ control: form.control, name: "category_type" });
  const selectedParent = useWatch({ control: form.control, name: "parent_id" });
  // Parents must share the child's kind; a category can never be its own parent.
  const eligibleParents = useMemo(
    () =>
      parentOptions.filter(
        (option) => option.id !== category?.id && option.category_type === selectedType,
      ),
    [category?.id, parentOptions, selectedType],
  );
  const hasAdvancedError = Boolean(errors.cashflow_bucket || errors.color || errors.icon);
  const showAdvanced = advancedOpen || hasAdvancedError;

  useEffect(() => {
    if (selectedParent === "") return;
    // Only clear a parent we can prove is cross-type; it may live outside the loaded page.
    const known = parentOptions.find((option) => option.id === selectedParent);
    if (known && known.category_type !== selectedType) {
      setValue("parent_id", "");
    }
  }, [parentOptions, selectedParent, selectedType, setValue]);

  const categoryTypeLabel = (slug: string): string => {
    if (slug === "income") return ct.income;
    if (slug === "expense") return ct.expense;
    return formatSlugLabel(slug);
  };
  const isPending = mutation.isPending || form.formState.isSubmitting;

  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        void form.handleSubmit((values) => {
          mutation.mutate(values);
        })(event);
      }}
    >
      <FormField label={fm.name} htmlFor={`${idPrefix}-name`} error={errors.name?.message}>
        <Input id={`${idPrefix}-name`} maxLength={255} {...register("name")} />
      </FormField>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField
          label={fm.type}
          htmlFor={`${idPrefix}-type`}
          error={errors.category_type?.message}
        >
          <NativeSelect id={`${idPrefix}-type`} {...register("category_type")}>
            {CATEGORY_TYPE_SLUGS.map((type) => (
              <option key={type} value={type}>
                {categoryTypeLabel(type)}
              </option>
            ))}
          </NativeSelect>
        </FormField>
        <FormField
          label={fm.parent}
          htmlFor={`${idPrefix}-parent`}
          error={errors.parent_id?.message}
        >
          <NativeSelect id={`${idPrefix}-parent`} {...register("parent_id")}>
            <option value="">{fm.parentNone}</option>
            {eligibleParents.map((option) => (
              <option key={option.id} value={option.id}>
                {option.name}
              </option>
            ))}
          </NativeSelect>
        </FormField>
      </div>
      <details
        className="group rounded-lg border border-border px-3 py-2"
        open={showAdvanced}
        onToggle={(event) => {
          setAdvancedOpen(event.currentTarget.open);
        }}
      >
        <summary className="cursor-pointer select-none text-sm font-medium text-muted-foreground group-open:mb-3">
          {fm.advanced}
        </summary>
        <div className="space-y-3">
          <FormField
            label={fm.cashflowBucket}
            htmlFor={`${idPrefix}-bucket`}
            error={errors.cashflow_bucket?.message}
          >
            <NativeSelect id={`${idPrefix}-bucket`} {...register("cashflow_bucket")}>
              <option value="">{fm.cashflowBucketAuto}</option>
              {CASHFLOW_BUCKET_SLUGS.map((bucket) => (
                <option key={bucket} value={bucket}>
                  {fm.buckets[bucket] ?? CASHFLOW_BUCKET_LABELS[bucket]}
                </option>
              ))}
            </NativeSelect>
          </FormField>
          <div className="grid gap-3 sm:grid-cols-2">
            <FormField label={fm.icon} htmlFor={`${idPrefix}-icon`} error={errors.icon?.message}>
              <Input id={`${idPrefix}-icon`} maxLength={64} {...register("icon")} />
            </FormField>
            <FormField label={fm.color} htmlFor={`${idPrefix}-color`} error={errors.color?.message}>
              <Input
                id={`${idPrefix}-color`}
                maxLength={7}
                placeholder={fm.colorPlaceholder}
                {...register("color")}
              />
            </FormField>
          </div>
        </div>
      </details>
      {mode === "edit" ? (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" {...register("is_active")} />
          {fm.active}
        </label>
      ) : null}
      <FormRootError message={errors.root?.message} />
      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            onOpenChange(false);
          }}
        >
          {fm.cancel}
        </Button>
        <Button type="submit" disabled={isPending}>
          {isPending ? fm.saving : fm.save}
        </Button>
      </DialogFooter>
    </form>
  );
}

export function CategoryFormDialog({
  open,
  onOpenChange,
  mode,
  category,
  parentOptions,
  onGlobalMutationBlocked,
}: CategoryFormDialogProps) {
  const { messages } = useLocale();
  const fm = messages.categories.form;
  const formKey = mode === "edit" ? (category?.id ?? "edit") : "create";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{mode === "create" ? fm.createTitle : fm.editTitle}</DialogTitle>
          <DialogDescription>{fm.description}</DialogDescription>
        </DialogHeader>
        {open ? (
          <CategoryFormBody
            key={formKey}
            mode={mode}
            category={category}
            parentOptions={parentOptions}
            onOpenChange={onOpenChange}
            onGlobalMutationBlocked={onGlobalMutationBlocked}
          />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
