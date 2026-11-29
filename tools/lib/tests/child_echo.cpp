// The child of child_test.cpp: each line read from stdin is written back as "out: LINE" on stdout and "err: LINE" on
// stderr; "exit N" ends it with code N, "hang" stops reading (it then waits until it is killed), and the end of its
// stdin ends it with code 7, after "bye" on stderr with no line end.
#include <cstdio>
#include <iostream>
#include <string>
#include <thread>

int main()
{
    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.rfind("exit ", 0) == 0) {
            return std::stoi(line.substr(5));
        }
        if (line == "hang") {
            for (;;) {
                std::this_thread::sleep_for(std::chrono::seconds(1));
            }
        }
        std::cout << "out: " << line << "\n" << std::flush;
        std::cerr << "err: " << line << "\n" << std::flush; // CRLF on Windows, where stderr is in text mode
    }
    std::cerr << "bye" << std::flush;
    return 7;
}
