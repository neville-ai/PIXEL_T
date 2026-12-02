CREATE OR REPLACE FUNCTION public.handle_new_doctor_signup()
RETURNS TRIGGER
SECURITY DEFINER
SET search_path = pg_catalog, public
LANGUAGE plpgsql
AS $$
BEGIN
    IF (NEW.raw_user_meta_data ? 'full_name')
       AND COALESCE(NEW.raw_app_meta_data->>'role', '') <> 'admin'
    THEN
        IF NOT EXISTS (
            SELECT 1 FROM public.doctor_profiles dp WHERE dp.user_id = NEW.id
        ) THEN
            INSERT INTO public.doctor_profiles (
                user_id,
                full_name,
                hospital,
                primary_specialty,
                role,
                account_status,
                is_verified
            ) VALUES (
                NEW.id,
                COALESCE(NEW.raw_user_meta_data->>'full_name', ''),
                COALESCE(NEW.raw_user_meta_data->>'hospital', ''),
                COALESCE(NEW.raw_user_meta_data->>'primary_specialty', ''),
                'doctor',
                'pending',
                false
            );
        END IF;
    END IF;

    RETURN NEW;
EXCEPTION
    WHEN OTHERS THEN
        RAISE WARNING
            'handle_new_doctor_signup: failed to create doctor_profiles for user %: %',
            NEW.id, SQLERRM;
        RETURN NEW;
END;
$$;
