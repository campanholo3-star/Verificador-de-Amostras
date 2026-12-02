"""Ponto de entrada do Verificador e Contador de Amostras Espectrais."""

from sample_monitor.ui_main import SampleVerifierApp, _set_windows_app_id


def main() -> None:
    _set_windows_app_id()
    app = SampleVerifierApp()
    app.mainloop()


if __name__ == "__main__":
    main()
